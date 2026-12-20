"""Report templates: one Jinja file per template in the templates folder of the data volume."""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from reports import settings

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
TITLE = re.compile(r"\{#\s*(.*?)\s*#\}")
# Shared pieces of every report; previewing one shows the default report around it.
PARTIALS = ("header", "footer")
DEFAULT_REPORT = "sales-summary"


def directory() -> Path:
    return settings.DATA / "templates"


def valid(name: str) -> bool:
    return bool(NAME.fullmatch(name))


def read(name: str) -> str | None:
    if not valid(name):
        return None
    try:
        return (directory() / f"{name}.html").read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def title_of(name: str, source: str | None) -> str:
    m = TITLE.match(source or "")
    return m.group(1) if m and m.group(1) else name.replace("-", " ").capitalize()


def listing() -> list[dict]:
    out = []
    for path in sorted(directory().glob("*.html")):
        name = path.stem
        if valid(name):
            out.append({"name": name, "title": title_of(name, read(name)),
                        "kind": "part" if name in PARTIALS else "report"})
    return out


def write(name: str, source: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=directory(), prefix=".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(source)
        os.chmod(tmp, 0o644)
        os.replace(tmp, directory() / f"{name}.html")
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
