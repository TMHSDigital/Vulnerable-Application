"""Referee HTTP service (FastAPI)."""
from __future__ import annotations

import hmac
import json
import logging
import os
import sqlite3
import threading
import time
from contextlib import asynccontextmanager, closing
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel

from lab.answers import AnswerKey, load_answer_files, require_nonempty
from lab.errors import LabError
from lab.flags import RuntimeState, flag_for
from lab.seal import open_bundle
from referee import chains, poller

log = logging.getLogger("referee")

DEFAULT_STATE = "/lab/runtime/state.json"
DEFAULT_BUNDLE = "/lab/answers.enc"
DEFAULT_DB = "/data/referee.db"
NO_KEY = "no answer key loaded: answers.enc is empty; run `lab seal` and then `lab up` again"


class SubmitBody(BaseModel):
    flag: str


class EventBody(BaseModel):
    ref: str
    detail: dict = {}


def _same(a: str, b: str) -> bool:
    """Constant-time equality that tolerates non-ASCII input."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


class InstalledSet:
    """Set of installed tripwire digests persisted in SQLite (survives reload())."""

    def __init__(self, connect, lock):
        self.connect, self.lock = connect, lock
        with lock, closing(connect()) as db:
            db.execute("CREATE TABLE IF NOT EXISTS installed(digest TEXT PRIMARY KEY)")
            db.commit()

    def __contains__(self, digest: str) -> bool:
        with self.lock, closing(self.connect()) as db:
            return db.execute("SELECT 1 FROM installed WHERE digest=?", (digest,)).fetchone() is not None

    def add(self, digest: str) -> None:
        with self.lock, closing(self.connect()) as db:
            db.execute("INSERT OR IGNORE INTO installed(digest) VALUES (?)", (digest,))
            db.commit()


class Referee:
    def __init__(self, state_path: Path, bundle_path: Path, db_path: Path):
        self.state_path, self.bundle_path, self.db_path = Path(state_path), Path(bundle_path), Path(db_path)
        self.lock = threading.RLock()
        with closing(self._connect()) as db:
            db.execute("CREATE TABLE IF NOT EXISTS hits(ref TEXT NOT NULL, source TEXT NOT NULL, "
                       "detail TEXT, at REAL NOT NULL)")
            db.commit()
        self.state: RuntimeState | None = None
        self.state_error: str | None = None
        self.key: AnswerKey | None = None
        self.key_error: str | None = None
        self.tripwires: dict[str, dict[str, str]] = {}
        self.installed = InstalledSet(self._connect, self.lock)
        self._state_raw: bytes | None = None
        self.poller = poller.Poller(
            dsns=poller.dsns_from_env(), sql_files=lambda: self.tripwires,
            connect=lambda dsn: poller.default_connect(dsn), record=self.record,
            installed=self.installed)
        self.reload()

    def _connect(self) -> sqlite3.Connection:
        """Short-lived connection; callers close it (contextlib.closing)."""
        return sqlite3.connect(str(self.db_path), timeout=10)

    # -- loading -----------------------------------------------------------
    def reload(self) -> None:
        with self.lock:
            with closing(self._connect()) as db:
                db.execute("DELETE FROM hits")
                db.commit()
            self._load_state()
            self._load_key()

    def _load_state(self) -> None:
        try:
            raw = self.state_path.read_bytes()
            self.state = RuntimeState(**json.loads(raw.decode("utf-8")))
            self.state_error, self._state_raw = None, raw
        except (OSError, ValueError, TypeError) as exc:
            self.state, self._state_raw = None, None
            self.state_error = f"runtime state unavailable ({self.state_path}): {exc}"

    def refresh(self) -> None:
        """Pick up a new seed even if the best-effort /api/reload call never arrived."""
        with self.lock:
            try:
                raw = self.state_path.read_bytes()
            except OSError:
                return
            if raw == self._state_raw:
                return
            old_seed = self.state.seed if self.state else None
            self._load_state()
            if (self.state.seed if self.state else None) != old_seed:
                self.reload()

    def _load_key(self) -> None:
        self.key, self.tripwires, self.key_error = None, {}, None
        try:
            if self.bundle_path.is_file() and self.bundle_path.stat().st_size == 0:
                raise LabError(NO_KEY)
            files = open_bundle(self.bundle_path)
            key = load_answer_files(files)
            require_nonempty(key, self.bundle_path.name)
            self.key, self.tripwires = key, poller.tripwire_sql(files)
        except LabError as exc:
            self.key_error = exc.message

    # -- events ------------------------------------------------------------
    def record(self, ref: str, source: str, detail: dict | None = None) -> None:
        with self.lock, closing(self._connect()) as db:
            db.execute("INSERT INTO hits(ref, source, detail, at) VALUES (?,?,?,?)",
                       (ref, source, json.dumps(detail or {}), time.time()))
            db.commit()

    def _resolve(self) -> tuple[set[str], set[str]]:
        """Map recorded refs (ids or proof refs) to exploited vuln ids and reached objective ids."""
        assert self.key is not None
        vuln_refs = {v.id: v.id for v in self.key.vulns.values()}
        vuln_refs.update({v.proof.ref: v.id for v in self.key.vulns.values() if v.proof.ref})
        obj_refs = {o.id: o.id for o in self.key.objectives.values()}
        obj_refs.update({o.proof.ref: o.id for o in self.key.objectives.values() if o.proof.ref})
        exploited: set[str] = set()
        objectives: set[str] = set()
        with closing(self._connect()) as db:
            refs = [r for (r,) in db.execute("SELECT DISTINCT ref FROM hits")]
        for ref in refs:
            if ref in vuln_refs:
                exploited.add(vuln_refs[ref])
            if ref in obj_refs:
                objectives.add(obj_refs[ref])
        return exploited, objectives

    def match_flag(self, flag: str) -> list[str]:
        """Every id (vulnerabilities first, then objectives) whose flag equals `flag`.

        One flag can prove several ids: a vulnerability whose proof is also an objective's proof
        credits both, so neither drops out of progress once the other exists.
        """
        if self.state is None or self.key is None:
            return []
        found: list[str] = []
        for v in sorted(self.key.vulns.values(), key=lambda x: x.id):
            if not v.decoy and v.proof.kind == "flag" and v.proof.ref:
                if _same(flag_for(self.state.seed, v.proof.ref), flag):
                    found.append(v.id)
        for o in sorted(self.key.objectives.values(), key=lambda x: x.id):
            if o.proof.kind == "flag" and o.proof.ref:
                if _same(flag_for(self.state.seed, o.proof.ref), flag):
                    found.append(o.id)
        return found


def create_app(state_path=None, bundle_path=None, db_path=None, start_poller: bool = True) -> FastAPI:
    ref = Referee(
        state_path or os.environ.get("REFEREE_STATE_PATH", DEFAULT_STATE),
        bundle_path or os.environ.get("REFEREE_BUNDLE_PATH", DEFAULT_BUNDLE),
        db_path or os.environ.get("REFEREE_DB_PATH", DEFAULT_DB),
    )

    @asynccontextmanager
    async def lifespan(_app):
        if start_poller:
            ref.poller.start()
        yield
        ref.poller.stop()

    app = FastAPI(title="vulnlab referee", lifespan=lifespan)
    app.state.referee = ref

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.post("/api/submit")
    def submit(body: SubmitBody):
        with ref.lock:
            ref.refresh()
            hits = ref.match_flag(body.flag.strip())
            for hit in hits:
                ref.record(hit, "flag")
        # `ref` is the first id credited (kept for older clients); `refs` lists every id.
        return {"accepted": bool(hits), "ref": hits[0] if hits else None, "refs": hits}

    @app.post("/api/events", status_code=204)
    def events(body: EventBody, x_lab_token: str | None = Header(default=None)):
        ref.refresh()
        if ref.state is None:
            raise HTTPException(503, ref.state_error or "no runtime state")
        expected = flag_for(ref.state.seed, "events-token")
        if x_lab_token is None or not _same(x_lab_token, expected):
            raise HTTPException(401, "missing or invalid X-Lab-Token")
        ref.record(body.ref, "event", body.detail)
        return Response(status_code=204)

    @app.get("/api/progress")
    def progress():
        with ref.lock:
            ref.refresh()
            if ref.key is None:
                raise HTTPException(503, ref.key_error or NO_KEY)
            if ref.state is None:
                raise HTTPException(503, ref.state_error or "no runtime state")
            exploited, objectives = ref._resolve()
            states, unplanned = chains.evaluate(ref.key, exploited, objectives)
            return {"seed_started_at": ref.state.started_at, "exploited": sorted(exploited),
                    "objectives": sorted(objectives), "chains": states, "unplanned": unplanned}

    @app.post("/api/reload")
    def reload():
        ref.reload()
        return {"ok": True, "answer_key": ref.key is not None}

    return app
