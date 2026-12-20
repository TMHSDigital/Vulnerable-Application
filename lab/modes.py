"""Run modes (compose/modes.yaml) and port pre-checks."""
from __future__ import annotations

import errno
import os
import socket
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from lab.answers import MODES, AnswerKey
from lab.errors import LabError
from lab.paths import repo_root

COMPOSE_FILES = ("compose/base.yml", "compose/northgate.yml")
CORE_SERVICES = ("referee", "edge", "ns-mail")
PORT_VARS = (("LAB_HTTP_PORT", 80), ("LAB_REFEREE_PORT", 8099))
_IN_USE = {errno.EADDRINUSE, 10048}  # 10048 = WSAEADDRINUSE
HOOKS_VAR = ("LAB_HOOKS_PORT", 8098)


@dataclass
class ModePlan:
    files: list[Path]
    profiles: list[str]
    services: list[str] | None


@lru_cache(maxsize=1)
def _mode_table() -> dict[str, dict]:
    path = repo_root() / "compose" / "modes.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))["modes"]


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def resolve_mode(mode: str, arg: str | None, key: AnswerKey | None) -> ModePlan:
    files = [Path(f) for f in COMPOSE_FILES]
    table = _mode_table()
    if mode in ("target", "vuln"):
        if not arg:
            what = "a service name" if mode == "target" else "a vulnerability id"
            raise LabError(f"mode {mode} needs {what}: lab up {mode} <arg>")
        profiles = list(table["full"]["profiles"])
        if mode == "target":
            return ModePlan(files, profiles, _dedupe([arg, *CORE_SERVICES]))
        if key is None:
            raise LabError("mode vuln needs the answer key (answers.enc); run `lab unlock` or restore answers.enc")
        vuln = key.vulns.get(arg)
        if vuln is None:
            raise LabError(f"unknown vulnerability id {arg}")
        return ModePlan(files, profiles, _dedupe([vuln.service, *vuln.requires_services, *CORE_SERVICES]))
    if mode in table:
        return ModePlan(files, list(table[mode]["profiles"]), None)
    raise LabError(f"unknown mode {mode!r}; valid modes: {', '.join(MODES)}")


def _env_port(var: str, default: int) -> int:
    raw = os.environ.get(var, "")
    try:
        return int(raw) if raw else default
    except ValueError as exc:
        raise LabError(f"{var} must be a port number, got {raw!r}") from exc


def required_ports(test_hooks: bool) -> list[int]:
    pairs = list(PORT_VARS) + ([HOOKS_VAR] if test_hooks else [])
    return [_env_port(var, default) for var, default in pairs]


def check_ports_free(ports: list[int], bind: str | None = None) -> None:
    bind = bind or os.environ.get("LAB_BIND") or "127.0.0.1"
    names = {_env_port(v, d): v for v, d in (*PORT_VARS, HOOKS_VAR)}
    for port in ports:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind((bind, port))
            except OSError as exc:
                # Only a real conflict counts; EACCES etc. (e.g. port 80 as non-root)
                # says nothing about whether Docker can publish it.
                if exc.errno not in _IN_USE:
                    continue
                var = names.get(port, "LAB_HTTP_PORT")
                raise LabError(
                    f"port {port} is already in use on {bind}; set {var} to another port"
                ) from exc
