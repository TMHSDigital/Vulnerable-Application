"""Machine API for the scheduler and spreadsheets: /api/v1/*, authenticated with the X-Api-Key header."""
from __future__ import annotations

import hashlib
import os

from flask import Blueprint, current_app, jsonify, request

from reports import db, store

bp = Blueprint("api", __name__, url_prefix="/api/v1")

_SALT = b"northgate-reports-api"
_ROUNDS = 8000


def _digest(ch: str) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", ch.encode("utf-8"), _SALT, _ROUNDS)


class ApiKey:
    """The service key."""

    def __init__(self, key: str):
        self._digests = [_digest(ch) for ch in key]

    def matches(self, given: str) -> bool:
        if not self._digests or len(given) != len(self._digests):
            return False
        for ch, expected in zip(given, self._digests):
            if _digest(ch) != expected:
                return False
        return True


def init_app(app) -> None:
    app.extensions["api_key"] = ApiKey(os.environ.get("API_KEY", ""))
    app.register_blueprint(bp)


@bp.before_request
def _authenticate():
    if not current_app.extensions["api_key"].matches(request.headers.get("X-Api-Key", "")):
        return jsonify(error="missing or invalid API key"), 401
    return None


@bp.get("/reports")
def saved_reports():
    rows = db.query("SELECT id, title, owner_email, shared, created_at FROM saved_reports ORDER BY id")
    return jsonify(reports=[{"id": r["id"], "title": r["title"], "owner": r["owner_email"], "shared": r["shared"],
                             "created_at": r["created_at"].isoformat()} for r in rows])


@bp.get("/templates")
def templates():
    return jsonify(templates=store.listing())


@bp.get("/admin")
def admin():
    config = current_app.config["REPORTS"]
    settings = {r["key"]: r["value"] for r in db.query("SELECT key, value FROM report_settings ORDER BY key")}
    return jsonify(
        service=config["service_name"],
        retention_days=config["retention_days"],
        scheduler={"interval_minutes": config["interval_minutes"], "workers": config["scheduler_workers"]},
        settings=settings,
        templates=len(store.listing()),
    )
