"""One-shot seeder: `python -m seed`.

Environment:
  NS_SEED_DSN   DSN of the Northgate database (local socket, superuser)
  NS_FLAGS_DIR  directory of per-service JSON files (default /flags; may be missing or empty)
  NS_VOLUMES    directory holding one mount per named volume (default /vol)
  NS_REPORT_TAG per-reset value stored for lab bookkeeping (optional)
  NS_DESK_TAG   another per-reset value stored the same way (optional)
  NS_CONSOLE_TAG  per-reset value naming the shop owner's managed device; its sha256 is stored (optional)
  NS_DB_<ROLE>_PASSWORD  per-seed password for each application role; set on every run (optional)
  NS_PERSONA_<NAME>_PASSWORD  per-seed password of each simulated person's account (required)
  NS_API_TOKENS  per-seed staff API tokens, "username:token,..." (required)
  NS_SEED_SECRET per-seed key mixed into every other seeded credential (required)

Running again with unchanged inputs does nothing; changed inputs wipe and reseed.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

from seed import common, northgate

STATE_DDL = "CREATE TABLE IF NOT EXISTS seed_state (name text PRIMARY KEY, digest text NOT NULL)"


def load_flags(directory: Path) -> dict[str, dict[str, str]]:
    flags: dict[str, dict[str, str]] = {}
    if directory.is_dir():
        for path in sorted(directory.glob("*.json")):
            flags[path.stem] = json.loads(path.read_text(encoding="utf-8"))
    return flags


def digest_of(plan: northgate.SeedPlan) -> str:
    h = hashlib.sha256()
    for statement in plan.sql:
        h.update(statement.encode("utf-8") + b"\x00")
    for key in sorted(plan.files):
        h.update(key.encode("utf-8") + b"\x00" + plan.files[key] + b"\x00")
    return h.hexdigest()


def connect(dsn: str):
    import psycopg

    last: Exception | None = None
    for _ in range(60):
        try:
            return psycopg.connect(dsn, connect_timeout=3)
        except psycopg.OperationalError as exc:
            last = exc
            time.sleep(2)
    raise SystemExit(f"database not reachable: {last}")


def _mtime(key: str) -> int:
    """Fixed modification time for a seeded path: the epoch plus a per-path offset."""
    return int(common.EPOCH.timestamp()) + common.rng("mtime:" + key).randrange(86400 * 30, 86400 * 300)


def _stamp(path: Path, key: str, owner: int = 0) -> None:
    when = _mtime(key)
    os.utime(path, (when, when))
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        os.chown(path, owner, owner)


def _private_owner(plan: northgate.SeedPlan, volumes: Path, path: Path) -> int | None:
    for key, uid in plan.private_dirs.items():
        root = volumes / key.partition(":")[0] / key.partition(":")[2].lstrip("/")
        if path == root or root in path.parents:
            return uid
    return None


def write_files(plan: northgate.SeedPlan, volumes: Path) -> None:
    roots = {key.partition(":")[0] for key in plan.files}
    for name in sorted(roots):
        root = volumes / name
        root.mkdir(parents=True, exist_ok=True)
        for child in root.iterdir():
            shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
    for key, data in plan.files.items():
        name, _, path = key.partition(":")
        root = volumes / name
        target = root / path.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o644)
    for key in plan.writable_dirs:
        name, _, path = key.partition(":")
        (volumes / name / path.lstrip("/")).mkdir(parents=True, exist_ok=True)
    writable = {(volumes / k.partition(":")[0] / k.partition(":")[2].lstrip("/")) for k in plan.writable_dirs}
    # Deepest paths first so a directory's own time is set after its children are stamped.
    paths = sorted((p for name in sorted(roots) for p in (volumes / name).rglob("*")),
                   key=lambda p: len(p.parts), reverse=True)
    for path in [*paths, *(volumes / name for name in sorted(roots))]:
        rel = path.relative_to(volumes).as_posix()
        owner = _private_owner(plan, volumes, path)
        if owner is not None:
            path.chmod(0o700 if path.is_dir() else 0o400)
        elif path.is_dir():
            path.chmod(0o777 if path in writable else 0o755)
        _stamp(path, rel, owner or 0)


def files_present(plan: northgate.SeedPlan, volumes: Path) -> bool:
    return all((volumes / k.partition(":")[0] / k.partition(":")[2].lstrip("/")).is_file()
               for k in plan.files)


ROLE_PASSWORD_ENV = re.compile(r"NS_DB_((?:NS|LAB)_[A-Z]+)_PASSWORD")


def role_passwords(environ) -> dict[str, str]:
    """{role: password} from NS_DB_<ROLE>_PASSWORD variables; empty values are left alone."""
    out = {}
    for key, value in environ.items():
        m = ROLE_PASSWORD_ENV.fullmatch(key)
        if m and value:
            out[m.group(1).lower()] = value
    return out


def persona_passwords(environ) -> dict[str, str]:
    """{persona: password} from NS_PERSONA_<NAME>_PASSWORD; every persona must have one."""
    out = {name: environ.get(f"NS_PERSONA_{name.upper()}_PASSWORD", "") for name in northgate.PERSONAS}
    missing = sorted(k for k, v in out.items() if not v)
    if missing:
        raise SystemExit("missing persona passwords: " + ", ".join(
            f"NS_PERSONA_{k.upper()}_PASSWORD" for k in missing))
    return out


def api_tokens(environ) -> dict[str, str]:
    """{username: token} from NS_API_TOKENS ("name:token,..."); every token holder must have one."""
    out = {}
    for item in environ.get("NS_API_TOKENS", "").split(","):
        name, _, token = item.strip().partition(":")
        if name and token:
            out[name] = token
    missing = [n for n in northgate.API_TOKEN_HOLDERS if not out.get(n)]
    if missing:
        raise SystemExit("NS_API_TOKENS has no token for: " + ", ".join(missing))
    return out


def seed_secret(environ) -> str:
    value = environ.get("NS_SEED_SECRET", "")
    if len(value) < 32:
        raise SystemExit("NS_SEED_SECRET is missing or too short (set by `lab up`)")
    return value


def set_role_passwords(conn, passwords: dict[str, str]) -> None:
    from psycopg import sql

    for role, password in sorted(passwords.items()):
        conn.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(role), sql.Literal(password)))
    conn.commit()


def write_context(conn, tag: str, name: str = "report") -> None:
    """Store a per-reset value (its table exists once the database is initialised)."""
    if not tag:
        return
    conn.execute("INSERT INTO lab_tw_ctx (name, value) VALUES (%s, %s) "
                 "ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value", (name, tag))
    conn.commit()


def write_device_ref(conn, tag: str, subject: str = "admin") -> None:
    """Store sha256(tag) as the managed-device reference of `subject` (replacing any earlier one).

    Without a tag (a run that was not given one) the stored reference is left as it is."""
    if not tag:
        return
    conn.execute("DELETE FROM session_refs WHERE scope = 'admin-device'")
    conn.execute("INSERT INTO session_refs (subject, scope, ref) VALUES (%s, 'admin-device', %s)",
                 (subject, hashlib.sha256(tag.encode()).hexdigest()))
    conn.commit()


def main() -> int:
    dsn = os.environ["NS_SEED_DSN"]
    flags_dir = Path(os.environ.get("NS_FLAGS_DIR", "/flags"))
    volumes = Path(os.environ.get("NS_VOLUMES", "/vol"))
    plan = northgate.build(load_flags(flags_dir), persona_passwords(os.environ), api_tokens(os.environ),
                           seed_secret(os.environ))
    digest = digest_of(plan)
    with connect(dsn) as conn:
        conn.execute(STATE_DDL)
        conn.commit()
        set_role_passwords(conn, role_passwords(os.environ))
        write_context(conn, os.environ.get("NS_REPORT_TAG", ""))
        write_context(conn, os.environ.get("NS_DESK_TAG", ""), "desk")
        row = conn.execute("SELECT digest FROM seed_state WHERE name = 'northgate'").fetchone()
        if row and row[0] == digest and files_present(plan, volumes):
            write_device_ref(conn, os.environ.get("NS_CONSOLE_TAG", ""))
            print("northgate data already seeded; nothing to do")
            return 0
        with conn.transaction():
            # Load rows without running any row-level triggers.
            conn.execute("SET LOCAL session_replication_role = replica")
            conn.execute("TRUNCATE lab_audit_q")
            for statement in plan.sql:
                conn.execute(statement)
        write_files(plan, volumes)
        conn.execute("INSERT INTO seed_state (name, digest) VALUES ('northgate', %s) "
                     "ON CONFLICT (name) DO UPDATE SET digest = EXCLUDED.digest", (digest,))
        conn.commit()
        write_device_ref(conn, os.environ.get("NS_CONSOLE_TAG", ""))
    print(f"seeded northgate data: {len(plan.sql)} statements, {len(plan.files)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
