"""Shared helpers for the seeders: seeded randomness, SQL literals, and small file builders."""
from __future__ import annotations

import hashlib
import random
import struct
import zlib
from datetime import datetime, timedelta, timezone

SEED_ROOT = "northgate-v1"
EPOCH = datetime(2025, 1, 1, tzinfo=timezone.utc)


def rng(name: str) -> random.Random:
    """A generator seeded from the fixed root plus `name`: identical on every reset."""
    return random.Random(f"{SEED_ROOT}:{name}")


def ts(seconds: int) -> str:
    """Timestamp literal `seconds` after the fixed epoch (never the wall clock)."""
    return (EPOCH + timedelta(seconds=seconds)).strftime("%Y-%m-%d %H:%M:%S+00")


def day(days: int) -> str:
    return (EPOCH + timedelta(days=days)).strftime("%Y-%m-%d")


def q(value) -> str:
    """Render a Python value as a SQL literal (standard_conforming_strings is on)."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    text = str(value)
    if "\x00" in text:
        raise ValueError("NUL in SQL literal")
    return "'" + text.replace("'", "''") + "'"


def insert(table: str, columns: list[str], rows: list[tuple], chunk: int = 250) -> list[str]:
    out = []
    head = f"INSERT INTO {table} ({', '.join(columns)}) VALUES "
    for i in range(0, len(rows), chunk):
        body = ",\n".join("(" + ", ".join(q(v) for v in row) + ")" for row in rows[i:i + chunk])
        out.append(head + body)
    return out


def password_hash(password: str, salt_source: str) -> str:
    salt = hashlib.sha256(f"{SEED_ROOT}:salt:{salt_source}".encode()).hexdigest()[:16]
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 10000).hex()
    return f"pbkdf2_sha256$10000${salt}${digest}"


def locked_hash(salt_source: str) -> str:
    """A well-formed hash that no password matches (all-zero digest)."""
    salt = hashlib.sha256(f"{SEED_ROOT}:salt:{salt_source}".encode()).hexdigest()[:16]
    return f"pbkdf2_sha256$10000${salt}${'0' * 64}"


def opaque_hash(r: random.Random) -> str:
    """A well-formed hash of a password nobody knows."""
    return f"pbkdf2_sha256$10000${r.randbytes(8).hex()}${r.randbytes(32).hex()}"


# ---- tiny git repository writer (loose objects only) ------------------------------------

def _git_object(kind: str, body: bytes) -> tuple[str, bytes]:
    raw = f"{kind} {len(body)}".encode() + b"\x00" + body
    return hashlib.sha1(raw).hexdigest(), zlib.compress(raw, 6)


def git_repository(commits: list[tuple[str, dict[str, bytes], int]], author: str,
                   root: str) -> dict[str, bytes]:
    """Loose-object repository under `root`/.git; `commits` is oldest first
    (message, {path: content}, unix time). Returns {absolute path: bytes}."""
    files: dict[str, bytes] = {}

    def store(kind: str, body: bytes) -> str:
        sha, data = _git_object(kind, body)
        files[f"{root}/.git/objects/{sha[:2]}/{sha[2:]}"] = data
        return sha

    def tree(entries: dict[str, bytes]) -> str:
        nested: dict[str, dict[str, bytes]] = {}
        leaves: dict[str, bytes] = {}
        for path, content in entries.items():
            head, _, rest = path.partition("/")
            if rest:
                nested.setdefault(head, {})[rest] = content
            else:
                leaves[head] = content
        items = [(name, "100644", store("blob", data)) for name, data in leaves.items()]
        items += [(name, "40000", tree(sub)) for name, sub in nested.items()]
        body = b"".join(f"{mode} {name}".encode() + b"\x00" + bytes.fromhex(sha)
                        for name, mode, sha in sorted(items, key=lambda i: i[0] + ("/" if i[1] == "40000" else "")))
        return store("tree", body)

    parent = None
    for message, entries, when in commits:
        lines = [f"tree {tree(entries)}"]
        if parent:
            lines.append(f"parent {parent}")
        lines += [f"author {author} {when} +0000", f"committer {author} {when} +0000", "", message, ""]
        parent = store("commit", "\n".join(lines).encode())
    files[f"{root}/.git/HEAD"] = b"ref: refs/heads/main\n"
    files[f"{root}/.git/refs/heads/main"] = (parent or "").encode() + b"\n"
    files[f"{root}/.git/config"] = b"[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = false\n"
    return files


def png(red: int, green: int, blue: int, size: int = 16) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    rows = b"".join(b"\x00" + bytes([red, green, blue]) * size for _ in range(size))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))
