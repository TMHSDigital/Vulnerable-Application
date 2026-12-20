"""Tripwire poller: installs tripwire SQL into each service database and drains `lab_audit_q`."""
from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
from typing import Callable

log = logging.getLogger("referee.poller")

PREFIX = "REFEREE_DB_"
INTERVAL = 5.0
_SQL_NAME = re.compile(r"(?:^|/)tripwires/([^/]+)/([^/]+\.sql)$")
DRAIN_SQL = "DELETE FROM lab_audit_q RETURNING ref"


def norm(service: str) -> str:
    return service.lower().replace("-", "_")


def dsns_from_env(environ: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ if environ is None else environ
    return {norm(k[len(PREFIX):]): v for k, v in env.items() if k.startswith(PREFIX) and v}


def tripwire_sql(files: dict[str, bytes]) -> dict[str, dict[str, str]]:
    """{normalised service: {file name: sql}} from bundle members under tripwires/<service>/."""
    out: dict[str, dict[str, str]] = {}
    for name, data in files.items():
        m = _SQL_NAME.search(name)
        if m:
            out.setdefault(norm(m.group(1)), {})[m.group(2)] = data.decode("utf-8")
    return out


def default_connect(dsn: str):
    import psycopg  # imported lazily: only needed when a database is configured

    return psycopg.connect(dsn, connect_timeout=3)


class Poller:
    def __init__(self, dsns: dict[str, str], sql_files: Callable[[], dict[str, dict[str, str]]],
                 connect: Callable[[str], object], record: Callable[[str, str], None],
                 installed: set[str]):
        self.dsns = dsns
        self.sql_files = sql_files
        self.connect = connect
        self.record = record
        self.installed = installed
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def poll_once(self) -> None:
        for service, dsn in self.dsns.items():
            try:
                self._poll_service(service, dsn)
            except Exception as exc:  # never crash the app; retry next cycle
                log.warning("poll of %s failed: %s", service, exc)

    def _poll_service(self, service: str, dsn: str) -> None:
        conn = self.connect(dsn)
        try:
            for fname, sql in sorted(self.sql_files().get(service, {}).items()):
                digest = hashlib.sha256(f"{service}/{fname}\0{sql}".encode()).hexdigest()
                if digest in self.installed:
                    continue
                try:
                    conn.execute(sql)
                    conn.commit()
                    self.installed.add(digest)
                except Exception as exc:  # one bad file must not block the others or the drain
                    log.warning("tripwire %s/%s failed to install: %s", service, fname, exc)
                    try:
                        conn.rollback()
                    except Exception:
                        pass
            rows = conn.execute(DRAIN_SQL).fetchall()
            conn.commit()
            for row in rows:
                self.record(row[0], f"poller:{service}")
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def start(self) -> None:
        if not self.dsns or self._thread:
            return
        self._thread = threading.Thread(target=self._loop, name="referee-poller", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.wait(INTERVAL):
            self.poll_once()

    def stop(self) -> None:
        self._stop.set()
