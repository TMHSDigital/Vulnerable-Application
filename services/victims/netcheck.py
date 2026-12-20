"""Isolation checks run inside the container by the live tests.

  python netcheck.py tcp host:port ...   -> {"host:port": true|false}  (true = connected)
  python netcheck.py browse url ...      -> {"url": {"ok": ..., ...}}  (Runner's own browser context)
"""
from __future__ import annotations

import asyncio
import json
import socket
import sys


def tcp(targets):
    out = {}
    for t in targets:
        host, _, port = t.rpartition(":")
        try:
            socket.create_connection((host, int(port)), timeout=4).close()
            out[t] = True
        except OSError:
            out[t] = False
    return out


async def browse(urls):
    from runner import Runner
    runner = Runner()
    await runner.start(announce=False)
    try:
        return {u: await runner.probe(u) for u in urls}
    finally:
        await runner.browser.close()


if __name__ == "__main__":
    mode, args = sys.argv[1], sys.argv[2:]
    print(json.dumps(tcp(args) if mode == "tcp" else asyncio.run(browse(args))))
