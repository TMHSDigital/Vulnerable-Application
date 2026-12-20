"""Control server on the private link: run a persona cycle, or open a link handed over."""
from __future__ import annotations

import asyncio
import json

import personas as P

MAX_QUEUE = 4


def _response(status: int, payload: dict) -> bytes:
    body = json.dumps(payload).encode()
    reason = {200: "OK", 400: "Bad Request", 404: "Not Found", 405: "Method Not Allowed",
              409: "Conflict"}.get(status, "Error")
    head = (f"HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n")
    return head.encode() + body


async def handle_request(runner, method: str, path: str, body: bytes = b"") -> bytes:
    if path == "/healthz":
        return _response(200, {"status": "ok"})
    if path.startswith("/run/") or path == "/open":
        if method != "POST":
            return _response(405, {"error": "use POST"})
        if runner.waiting >= MAX_QUEUE:
            return _response(409, {"error": "busy"})
        if path == "/open":
            try:
                url = json.loads(body or b"{}")["url"]
                assert isinstance(url, str)
            except (ValueError, KeyError, AssertionError):
                return _response(400, {"error": "expected {\"url\": ...}"})
            return _response(200, await runner.open_link(url))
        name = path[len("/run/"):]
        if name not in P.PERSONAS:
            return _response(404, {"error": f"unknown persona {name!r}"})
        return _response(200, await runner.run_cycle(name))
    return _response(404, {"error": "not found"})


async def serve(runner, host: str, port: int) -> None:
    async def client(reader, writer):
        try:
            line = await asyncio.wait_for(reader.readline(), 10)
            length = 0
            while True:
                header = await asyncio.wait_for(reader.readline(), 10)
                if not header.strip():
                    break
                name, _, value = header.decode("latin-1").partition(":")
                if name.lower() == "content-length":
                    length = min(int(value.strip() or 0), 8192)
            body = await asyncio.wait_for(reader.readexactly(length), 10) if length else b""
            parts = line.decode("latin-1").split()
            out = await handle_request(runner, parts[0], parts[1], body) if len(parts) >= 2 else _response(400, {})
            writer.write(out)
            await writer.drain()
        except Exception:
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(client, host, port)
    async with server:
        await server.serve_forever()
