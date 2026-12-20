"""Name-to-service map (compose/hosts.yaml) and the host's hosts-file entries."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml

from lab.errors import LabError
from lab.paths import repo_root


@lru_cache(maxsize=1)
def _load() -> dict[str, dict[str, str]]:
    return yaml.safe_load((repo_root() / "compose" / "hosts.yaml").read_text(encoding="utf-8"))


def service_for_host(host: str) -> str | None:
    for group in _load().values():
        if host in group:
            return group[host]
    return None


def hosts_lines() -> list[str]:
    names = list(_load()["public"])
    return [f"127.0.0.1 {' '.join(names)}"]


def hosts_file() -> Path:
    if os.name == "nt":
        return Path(r"C:\Windows\System32\drivers\etc\hosts")
    return Path("/etc/hosts")


def _append(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8") as fh:
        fh.write(text)


def write_hosts() -> bool:
    """Append the lab lines to the hosts file; return False if already present."""
    path = hosts_file()
    try:
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        have = {" ".join(line.split()) for line in existing.splitlines()}
        missing = [ln for ln in hosts_lines() if ln not in have]
        if not missing:
            return False
        prefix = "" if not existing or existing.endswith("\n") else "\n"
        _append(path, prefix + "\n".join(missing) + "\n")
    except PermissionError as exc:
        raise LabError(
            f"cannot write {path}: permission denied. Re-run from an administrator "
            "shell (Windows) or with sudo (Linux/macOS)."
        ) from exc
    return True
