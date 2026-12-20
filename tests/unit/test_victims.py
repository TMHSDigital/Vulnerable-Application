"""Unit tests for the victims services (no browser, no network)."""
import asyncio
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SERVICES = Path(__file__).resolve().parents[2] / "services"
sys.path.insert(0, str(SERVICES / "victims"))

import personas  # noqa: E402
import runner  # noqa: E402
import server  # noqa: E402


def _ctl():
    spec = importlib.util.spec_from_file_location("victims_ctl", SERVICES / "victims-ctl" / "ctl.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_creds_read_from_env():
    env = {"PERSONA_STAFF_USERNAME": "u", "PERSONA_STAFF_PASSWORD": "p", "PERSONA_OWNER_USERNAME": "x"}
    assert personas.creds("staff", env) == {"username": "u", "password": "p"}


def test_persona_table_matches_seed():
    from seed.northgate import PERSONAS as seeded
    assert set(personas.PERSONAS) | {personas.MAIL_READER} == set(seeded)


class _Runner:
    waiting = 0

    async def run_cycle(self, name):
        return {"visited": [name], "errors": []}

    async def open_link(self, url):
        return {"visited": [url], "errors": []}


def _call(method, path, body=b"", r=None):
    return asyncio.run(server.handle_request(r or _Runner(), method, path, body))


def test_server_routes():
    assert _call("POST", "/run/staff").startswith(b"HTTP/1.1 200")
    assert _call("POST", "/run/nobody").startswith(b"HTTP/1.1 404")
    assert _call("GET", "/run/staff").startswith(b"HTTP/1.1 405")
    out = _call("POST", "/open", b'{"url": "http://shop.northgate.test/x"}')
    assert out.startswith(b"HTTP/1.1 200") and b"shop.northgate.test/x" in out
    assert _call("POST", "/open", b"{}").startswith(b"HTTP/1.1 400")


def test_server_refuses_when_queue_is_full():
    r = _Runner()
    r.waiting = server.MAX_QUEUE
    assert _call("POST", "/run/staff", r=r).startswith(b"HTTP/1.1 409")


def test_ctl_dedupes_by_message_id_and_stays_bounded():
    ctl = _ctl()
    assert ctl.remember("a") and not ctl.remember("a")
    for i in range(ctl.MAX_REMEMBERED + 50):
        ctl.remember(f"m{i}")
    assert len(ctl._handled) == ctl.MAX_REMEMBERED


def _mail_fixture(ctl, monkeypatch, push):
    monkeypatch.setattr(ctl, "OWNER", "owner@northgate.test")
    ctl._handled.clear()
    mail = {"messages": [{"ID": "1", "To": [{"Address": "Owner@northgate.test"}]},
                         {"ID": "2", "To": [{"Address": "owner@northgate.test"}]},
                         {"ID": "3", "To": [{"Address": "someone@northgate.test"}]}]}
    deleted, pushed = [], []

    def fake_call(method, url, body=None, timeout=10):
        if url.endswith("/api/v1/messages") and method == "GET":
            return {"messages": [m for m in mail["messages"] if m["ID"] not in deleted]}
        if "/api/v1/message/" in url:
            return {"Text": "reset: http://shop.northgate.test/r?t=1"}
        if method == "DELETE":
            deleted.extend(body["IDs"])
            return "ok"
        pushed.append(body["url"])
        return push(body["url"])

    monkeypatch.setattr(ctl, "call", fake_call)
    return pushed, deleted


def test_ctl_pushes_links_of_each_new_message_even_when_url_repeats(monkeypatch):
    ctl = _ctl()
    pushed, deleted = _mail_fixture(ctl, monkeypatch, lambda u: {"visited": [u], "errors": []})
    first = ctl.read_mail()
    assert pushed == ["http://shop.northgate.test/r?t=1"] * 2 and deleted == ["1", "2"]
    assert first["errors"] == []
    ctl.read_mail()                      # same messages again: nothing new
    assert len(pushed) == 2


def test_failed_push_keeps_the_mail_and_retries_next_poll(monkeypatch):
    ctl = _ctl()
    state = {"up": False}

    def push(url):
        if not state["up"]:
            raise OSError("connection refused")
        return {"visited": [url], "errors": []}

    pushed, deleted = _mail_fixture(ctl, monkeypatch, push)
    first = ctl.read_mail()
    assert deleted == [] and not ctl._handled           # nothing lost, nothing remembered
    assert any("push" in e for e in first["errors"])
    state["up"] = True
    second = ctl.read_mail()
    assert deleted == ["1", "2"] and second["visited"] == ["http://shop.northgate.test/r?t=1"] * 2


def test_page_errors_do_not_count_as_a_failed_push(monkeypatch):
    ctl = _ctl()
    pushed, deleted = _mail_fixture(ctl, monkeypatch, lambda u: {"visited": [u], "errors": [f"GET {u} -> 502"]})
    result = ctl.read_mail()
    assert deleted == ["1", "2"] and len(result["errors"]) == 2


def test_ctl_reports_missing_owner_address(monkeypatch):
    ctl = _ctl()
    monkeypatch.setattr(ctl, "OWNER", "")
    assert "personas.env" in ctl.read_mail()["errors"][0]


def test_links_in_message_dedupes():
    msg = {"HTML": '<a href="http://shop.northgate.test/r/1">x</a>', "Text": "see http://shop.northgate.test/r/1."}
    assert _ctl().links_in(msg) == ["http://shop.northgate.test/r/1"]


def test_runner_reports_missing_credentials():
    r = runner.Runner(env={})

    async def go():
        async def body(ctx, visited, errors):
            await r._work_session(personas.PERSONAS["staff"], ctx, visited, errors)
        class Ctx:
            async def new_page(self):
                return object()
        v, e = [], []
        await body(Ctx(), v, e)
        return e

    assert runner.NO_CREDS in asyncio.run(go())


def test_cycle_deadline_and_single_browser(monkeypatch):
    """A hung body is cut off at the deadline and the browser is relaunched once, under the lock."""
    monkeypatch.setattr(runner, "CYCLE_DEADLINE", 0.2)
    launches = []

    class Browser:
        def is_connected(self): return True
        async def close(self): pass
        async def new_context(self, **kw):
            class C:
                def set_default_timeout(s, t): pass
                def set_default_navigation_timeout(s, t): pass
                async def close(s): pass
            return C()

    class Chromium:
        async def launch(self, **kw):
            launches.append(1)
            return Browser()

    class PW:
        chromium = Chromium()

    r = runner.Runner(env={})
    r._pw = PW()

    async def go():
        async def hang(ctx, v, e):
            await asyncio.sleep(5)
        return await asyncio.gather(r._cycle(hang), r._cycle(hang))

    results = asyncio.run(go())
    assert all("timed out" in x["errors"][0] for x in results)
    assert len(launches) == 1 + 2        # first start, then one forced relaunch per timed-out cycle


def test_timers_are_off_with_hooks():
    assert runner.timers_off({"LAB_TEST_HOOKS": "1"}) and not runner.timers_off({"LAB_TEST_HOOKS": "0"})


def test_browser_start_timeout_is_not_reported_as_a_cycle_timeout():
    r = runner.Runner(env={})

    async def broken():
        raise asyncio.TimeoutError()

    r._new_context = broken

    async def forced(force=False):
        pass

    r._ensure_browser = forced

    async def go():
        async def body(c, v, e):
            pass
        return await r._cycle(body)

    errors = asyncio.run(go())["errors"]
    assert errors == ["timed out starting the browser"]


def test_managed_device_cookie_comes_from_the_named_variable():
    """Each persona with a device names the variable holding its per-reset marker."""
    for name, persona in personas.PERSONAS.items():
        if persona.device:
            site, cookie, var = persona.device
            assert site.startswith("http://") and cookie and var.startswith("LAB_"), name
    added = []
    r = runner.Runner(env={"LAB_CONSOLE_TAG": "m-1", "LAB_DESK_TAG": "d-1"})

    class Ctx:
        async def add_cookies(self, cookies):
            added.extend(cookies)

        async def new_page(self):
            raise RuntimeError("stop")

    async def go():
        for name in ("owner", "staff"):
            try:
                await r._work_session(personas.PERSONAS[name], Ctx(), [], [])
            except RuntimeError:
                pass

    asyncio.run(go())
    values = {(c["name"], c["value"]) for c in added}
    assert ("ng_device", "m-1") in values and ("ng_device", "d-1") in values
