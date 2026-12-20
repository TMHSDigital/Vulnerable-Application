"""Drives the simulated people with one shared headless Chromium.

This container is on the public network and the private link to victims-ctl only.
It has no route to management services, so there is nothing to filter in the browser.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from urllib.parse import urlsplit

import personas as P

log = logging.getLogger("victims")
PAGE_TIMEOUT_MS = 20_000
CYCLE_DEADLINE = 60.0      # whole cycle, seconds
STEP_TIMEOUT = 10.0        # launching, new context, closing
ALIVE_FILE = "/tmp/alive"
NO_CREDS = "no credentials in the environment: runtime/personas.env is missing or empty (run `lab up`)"
REPORT_PATH = "/csp-report"
CHROMIUM_ARGS = ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]


class Runner:
    def __init__(self, env: dict[str, str] | None = None):
        self.env = dict(os.environ if env is None else env)
        self._pw = None
        self.browser = None
        self._browser_lock = asyncio.Lock()   # only one browser ever exists
        self._cycle_lock = asyncio.Lock()     # one cycle at a time
        self.waiting = 0

    async def start(self, announce: bool = True) -> None:
        from playwright.async_api import async_playwright
        if announce:
            try:
                os.remove(ALIVE_FILE)
            except FileNotFoundError:
                pass
        self._pw = await async_playwright().start()
        await self._ensure_browser()
        if announce:
            with open(ALIVE_FILE, "w", encoding="ascii") as fh:
                fh.write("ok")

    async def _ensure_browser(self, force: bool = False) -> None:
        async with self._browser_lock:
            if self.browser is not None and self.browser.is_connected() and not force:
                return
            old, self.browser = self.browser, None
            if old is not None:
                try:
                    await asyncio.wait_for(old.close(), 5)
                except Exception:
                    log.warning("old browser did not close cleanly")
            self.browser = await asyncio.wait_for(
                self._pw.chromium.launch(headless=True, args=CHROMIUM_ARGS), STEP_TIMEOUT * 3)

    async def _new_context(self):
        await self._ensure_browser()
        ctx = await asyncio.wait_for(self.browser.new_context(service_workers="block"), STEP_TIMEOUT)
        ctx.set_default_timeout(PAGE_TIMEOUT_MS)
        ctx.set_default_navigation_timeout(PAGE_TIMEOUT_MS)
        return ctx

    async def _cycle(self, body) -> dict:
        """Run body(ctx, visited, errors) under the cycle lock and an overall deadline."""
        visited: list[str] = []
        errors: list[str] = []
        self.waiting += 1
        try:
            async with self._cycle_lock:
                broken = False
                ctx = None
                stage = "starting the browser"
                try:
                    ctx = await self._new_context()
                    stage = "running"
                    await asyncio.wait_for(body(ctx, visited, errors), CYCLE_DEADLINE)
                except asyncio.TimeoutError:
                    if stage == "running":
                        errors.append(f"cycle timed out after {CYCLE_DEADLINE:.0f}s")
                    else:
                        errors.append(f"timed out {stage}")
                    broken = True
                except Exception as exc:  # reported, never fatal
                    errors.append(f"{type(exc).__name__}: {exc}")
                    broken = True
                finally:
                    if ctx is not None:
                        try:
                            await asyncio.wait_for(ctx.close(), STEP_TIMEOUT)
                        except Exception:
                            broken = True
                if broken:
                    try:
                        await self._ensure_browser(force=True)
                    except Exception as exc:
                        errors.append(f"browser relaunch failed: {exc}")
        finally:
            self.waiting -= 1
        for err in errors:
            log.warning("%s", err)
        return {"visited": visited, "errors": errors}

    async def run_cycle(self, name: str) -> dict:
        persona = P.PERSONAS[name]

        async def body(ctx, visited, errors):
            await self._work_session(persona, ctx, visited, errors)

        result = await self._cycle(body)
        result["errors"] = [f"{name}: {e}" for e in result["errors"]]
        return result

    async def open_link(self, url: str) -> dict:
        async def body(ctx, visited, errors):
            if urlsplit(url).scheme not in ("http", "https"):
                errors.append(f"not an http link: {url[:80]}")
                return
            page = await ctx.new_page()
            await self._visit(page, url, visited, errors)

        return await self._cycle(body)

    async def probe(self, url: str) -> dict:
        """Load a URL in a Runner context; used by the live isolation checks."""
        out: dict = {}

        async def body(ctx, visited, errors):
            page = await ctx.new_page()
            try:
                resp = await page.goto(url, wait_until="load")
                out.update(ok=True, status=resp.status if resp else None)
            except Exception as exc:
                out.update(ok=False, error=str(exc).splitlines()[0])

        await self._cycle(body)
        return out

    async def _visit(self, page, url: str, visited: list, errors: list) -> bool:
        try:
            resp = await page.goto(url, wait_until="load")
        except Exception as exc:
            errors.append(f"GET {url}: {type(exc).__name__}: {str(exc).splitlines()[0]}")
            return False
        visited.append(url)
        if resp is not None and resp.status >= 400:
            errors.append(f"GET {url} -> {resp.status}")
            return False
        return True

    async def _work_session(self, persona, ctx, visited, errors) -> None:
        if persona.cookies:
            await ctx.add_cookies([{"url": u, "name": n, "value": v} for u, n, v in persona.cookies])
        if persona.device and self.env.get(persona.device[2]):
            site, name, var = persona.device
            await ctx.add_cookies([{"url": site, "name": name, "value": self.env[var],
                                    "httpOnly": True, "sameSite": "Lax"}])
        page = await ctx.new_page()
        if persona.login:
            c = P.creds(persona.name, self.env)
            if "username" not in c or "password" not in c:
                errors.append(NO_CREDS)
                return
            lg = persona.login
            if not await self._visit(page, lg.url, visited, errors):
                return
            await page.fill(lg.username_field, c["username"])
            await page.fill(lg.password_field, c["password"])
            await page.click(lg.submit)
            await page.wait_for_load_state("load")
            if await page.locator(lg.password_field).count():
                errors.append("sign-in was not accepted")
                return
        for url in persona.pages:
            if await self._visit(page, url, visited, errors) and persona.dwell:
                await asyncio.sleep(persona.dwell)
        for reading in persona.readings:
            if not await self._visit(page, reading.url, visited, errors):
                continue
            hrefs = await page.eval_on_selector_all(reading.link_selector, "els => els.map(e => e.href)")
            # Each listing is read in full every cycle; the listing shows new items.
            for url in list(dict.fromkeys(hrefs))[: persona.max_follow]:
                if urlsplit(url).scheme in ("http", "https"):
                    sub = await ctx.new_page()
                    # Links other people wrote may be dead; that is their problem, not a failed cycle.
                    dead: list[str] = []
                    await self._visit(sub, url, visited, dead)
                    for note in dead:
                        log.info("%s: followed link failed: %s", persona.name, note)
                    await sub.close()
        if persona.browsing:
            await self._browse(persona, visited, errors)

    async def _browse(self, persona, visited, errors) -> None:
        """A fresh signed-out window for looking around the site."""
        ctx = await self._new_context()
        try:
            tag = self.env.get("LAB_REPORT_TAG")
            if tag:
                await ctx.add_cookies([{"name": "nsv", "value": tag, "domain": urlsplit(u).hostname,
                                        "path": REPORT_PATH} for u in persona.browsing])
            page = await ctx.new_page()
            for url in persona.browsing:
                await self._visit(page, url, visited, errors)
            await asyncio.sleep(1.0)   # let the page finish any background requests
        finally:
            await asyncio.wait_for(ctx.close(), STEP_TIMEOUT)

    async def loop(self, name: str) -> None:
        persona = P.PERSONAS[name]
        await asyncio.sleep(persona.offset)
        while True:
            started = time.monotonic()
            try:
                await self.run_cycle(name)
            except Exception:
                log.exception("%s: cycle failed", name)
            await asyncio.sleep(max(1.0, persona.interval - (time.monotonic() - started)))


def link_address(peer: str = "victims-ctl") -> str:
    """This container's address on the private link, found by routing towards the helper."""
    import socket
    peer_ip = socket.gethostbyname(peer)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((peer_ip, 9))
        return s.getsockname()[0]


def timers_off(env) -> bool:
    """With test hooks only hook-driven cycles run, so tests are not disturbed by timers."""
    return env.get("LAB_TEST_HOOKS") == "1"


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    if not P.creds("staff", os.environ):
        log.error(NO_CREDS)
    runner = Runner()
    await runner.start()
    from server import serve
    host = None
    for _ in range(30):
        try:
            host = link_address()
            break
        except OSError:
            await asyncio.sleep(2)
    if host is None:
        raise SystemExit("cannot find the private link address")
    loops = [] if timers_off(os.environ) else [runner.loop(n) for n in P.PERSONAS]
    await asyncio.gather(serve(runner, host, int(os.environ.get("HOOKS_PORT", "8098"))), *loops)


if __name__ == "__main__":
    asyncio.run(main())
