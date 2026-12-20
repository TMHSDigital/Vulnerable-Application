"""Mail-reading helper for the simulated owner.

Reads the owner's mail through the mail API (this container is on the management
network; the browser container is not) and hands each message's links to the
browser container. In test-hook mode it also relays /run/{persona} to it.
"""
from __future__ import annotations

import collections
import http.server
import json
import logging
import os
import re
import socketserver
import threading
import time
import urllib.error
import urllib.request

log = logging.getLogger("victims-ctl")
MAIL_API = os.environ.get("MAIL_API", "http://ns-mail:8025")
BROWSER = os.environ.get("VICTIMS_URL", "http://victims:8098")
OWNER = os.environ.get("PERSONA_INBOX_EMAIL", "").lower()
HOOKS = os.environ.get("LAB_TEST_HOOKS") == "1"
POLL = float(os.environ.get("POLL_SECONDS", "8"))
LINK_RE = re.compile(r"""https?://[^\s"'<>)\]]+""")
ALIVE_FILE = "/tmp/alive"
MAX_REMEMBERED = 500

_handled: "collections.OrderedDict[str, None]" = collections.OrderedDict()
_lock = threading.Lock()


def call(method: str, url: str, body: dict | None = None, timeout: float = 10):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return raw.decode(errors="replace")  # some answers are plain text


def links_in(message: dict) -> list[str]:
    found = LINK_RE.findall(message.get("HTML") or "") + LINK_RE.findall(message.get("Text") or "")
    return list(dict.fromkeys(u.rstrip(".,;&") for u in found))


def remember(message_id: str) -> bool:
    """Record a fully handled message id (True when new). Bounded; the mail is deleted too."""
    with _lock:
        if message_id in _handled:
            return False
        _handled[message_id] = None
        while len(_handled) > MAX_REMEMBERED:
            _handled.popitem(last=False)
        return True


def read_mail() -> dict:
    """Open the links of every new message to the owner; return {"visited", "errors"}."""
    result = {"visited": [], "errors": []}
    if not OWNER:
        result["errors"].append("no owner address in the environment: runtime/personas.env is missing or empty (run `lab up`)")
        log.error(result["errors"][0])
        return result
    listing = call("GET", MAIL_API + "/api/v1/messages") or {}
    for summary in listing.get("messages", []):
        if not any((t.get("Address") or "").lower() == OWNER for t in summary.get("To", [])):
            continue
        if summary["ID"] in _handled:
            continue
        message = call("GET", f"{MAIL_API}/api/v1/message/{summary['ID']}")
        pushed_all = True
        for url in links_in(message):
            try:
                out = call("POST", BROWSER + "/open", {"url": url}, timeout=90)
                result["visited"] += out.get("visited", [])
                result["errors"] += out.get("errors", [])   # page problems, not a failed hand-over
            except (OSError, ValueError) as exc:
                pushed_all = False
                result["errors"].append(f"push {url}: {exc}")
        if not pushed_all:
            continue          # keep the mail; the next poll retries it
        remember(summary["ID"])
        try:
            call("DELETE", MAIL_API + "/api/v1/messages", {"IDs": [summary["ID"]]})
        except (OSError, ValueError) as exc:
            result["errors"].append(f"delete {summary['ID']}: {exc}")
    return result


class Hooks(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status: int, body: bytes):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if not self.path.startswith("/run/"):
            return self._send(404, b'{"error": "not found"}')
        name = self.path[len("/run/"):]
        if name == "inbox":
            return self._send(200, json.dumps(read_mail()).encode())
        try:
            req = urllib.request.Request(BROWSER + self.path, data=b"", method="POST")
            with urllib.request.urlopen(req, timeout=120) as resp:
                self._send(resp.status, resp.read())
        except urllib.error.HTTPError as exc:
            self._send(exc.code, exc.read())
        except OSError as exc:
            self._send(502, json.dumps({"error": str(exc)}).encode())


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


def control_address() -> str:
    """Address on the one non-internal network (the one with the default route)."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))     # documentation address; nothing is sent
        return s.getsockname()[0]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    try:
        os.remove(ALIVE_FILE)
    except FileNotFoundError:
        pass
    if not OWNER:
        log.error("no owner address in the environment: runtime/personas.env is missing or empty (run `lab up`)")
    open(ALIVE_FILE, "w").write("ok")
    if HOOKS:
        # Bound to the control address only: not reachable over victims-link or mgmt.
        Server((control_address(), 8098), Hooks).serve_forever()   # mail is read only on request here
    while True:
        try:
            read_mail()
        except Exception as exc:
            log.warning("mail poll failed: %s", exc)
        time.sleep(POLL)


if __name__ == "__main__":
    main()
