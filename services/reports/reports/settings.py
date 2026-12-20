"""Service settings: data paths, the configuration files on the data volume and the environment."""
from __future__ import annotations

import configparser
import os
from pathlib import Path

DATA = Path(os.environ.get("REPORTS_DATA", "/srv/reports"))
SHARED = Path(os.environ.get("REPORTS_SHARED", "/srv/shared"))
COMPANY = "Northgate Supply Co."


def _read(name: str) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(DATA / "conf" / name, encoding="utf-8")
    return parser


def load() -> dict:
    main = _read("reports.ini")
    scheduler = _read("scheduler.ini")
    return {
        "service_name": main.get("reports", "title", fallback="Reports"),
        "retention_days": main.getint("reports", "retention_days", fallback=90),
        "interval_minutes": scheduler.getint("scheduler", "interval_minutes", fallback=30),
        "scheduler_workers": scheduler.getint("scheduler", "workers", fallback=1),
    }
