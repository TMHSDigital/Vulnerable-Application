"""Last-used report parameters, kept in the exchange folder shared with the staff portal."""
from __future__ import annotations

import logging
import os
import pickle
import tempfile
from pathlib import Path

from reports import settings

log = logging.getLogger(__name__)

DEFAULT_DAYS = 7


def normalise(raw: dict | None) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    try:
        days = int(raw.get("days", DEFAULT_DAYS))
    except (TypeError, ValueError):
        days = DEFAULT_DAYS
    params = {"days": min(max(days, 1), 365), "category": str(raw.get("category") or "")[:40]}
    if raw.get("title"):
        params["title"] = str(raw["title"])[:200]
    return params


def _path(name: str) -> Path:
    return settings.SHARED / f"{name}.params"


def remember(name: str, params: dict) -> None:
    try:
        fd, tmp = tempfile.mkstemp(dir=settings.SHARED, prefix=".", suffix=".tmp")
        with os.fdopen(fd, "wb") as fh:
            pickle.dump(params, fh)
        # The portal team tidies this folder, so the files stay writable for them.
        os.chmod(tmp, 0o666)
        os.replace(tmp, _path(name))
    except OSError as exc:
        log.warning("could not keep parameters for %s: %s", name, exc)


def recall(name: str) -> dict:
    try:
        with open(_path(name), "rb") as fh:
            value = pickle.load(fh)
    except FileNotFoundError:
        return {}
    except Exception as exc:  # a damaged or foreign file: start from the defaults
        log.warning("ignoring saved parameters for %s: %s", name, exc)
        return {}
    return value if isinstance(value, dict) else {}
