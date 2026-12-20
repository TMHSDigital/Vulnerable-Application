"""Database access. Each worker keeps one connection per account and reconnects when it drops."""
from __future__ import annotations

import logging
import os

import psycopg
from psycopg.rows import dict_row

log = logging.getLogger(__name__)

# Sales figures, customers and saved reports; the card summary uses the cards account.
MAIN = "DB_"
CARDS = "DB_OWNER_"

_connections: dict[str, psycopg.Connection] = {}


def _connect(account: str) -> psycopg.Connection:
    return psycopg.connect(
        host=os.environ.get("DB_HOST", "ns-db"),
        port=os.environ.get("DB_PORT", "5432"),
        dbname=os.environ.get("DB_NAME", "northgate"),
        user=os.environ.get(f"{account}USER", ""),
        password=os.environ.get(f"{account}PASSWORD", ""),
        connect_timeout=5,
        options="-c statement_timeout=5000",
        autocommit=True,
        row_factory=dict_row,
    )


def query(sql: str, args: tuple = (), account: str = MAIN) -> list[dict]:
    for attempt in (1, 2):
        conn = _connections.get(account)
        if conn is None or conn.closed:
            conn = _connections[account] = _connect(account)
        try:
            with conn.cursor() as cur:
                cur.execute(sql, args)
                return cur.fetchall()
        except psycopg.OperationalError as exc:
            log.warning("database connection lost (%s): %s", account.rstrip("_"), exc)
            conn.close()
            _connections.pop(account, None)
            if attempt == 2:
                raise
    return []
