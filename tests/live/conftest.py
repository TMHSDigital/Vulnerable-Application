"""Fixtures for tests that talk to a running lab (`lab up ...`). Skipped unless LAB_LIVE=1.

Contract:
- lab_url(host, path="/") -> str: logical URL for a lab hostname.
- http: httpx.Client; requests to lab_url(...) are routed to the edge port with Host set.
- referee: base URL string of the referee. in_attacker(cmd): CompletedProcess from exec in
  the attacker container. mailbox(): list of Mailpit messages. run_persona(name): POST to the hook.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILES = ["base.yml", "northgate.yml"]


def pytest_collection_modifyitems(config, items):
    if os.environ.get("LAB_LIVE") == "1":
        return
    skip = pytest.mark.skip(reason="live tests need a running lab (set LAB_LIVE=1)")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


def _http_port() -> str:
    return os.environ.get("LAB_HTTP_PORT") or "80"


def _bind_host() -> str:
    bind = os.environ.get("LAB_BIND") or "127.0.0.1"
    return "127.0.0.1" if bind == "0.0.0.0" else bind


def lab_url(host: str, path: str = "/") -> str:
    """Logical URL for a lab hostname, e.g. lab_url("shop.northgate.test", "/cart").

    The URL names `host` (no hosts-file edit needed); pass it to the `http` fixture, whose
    transport connects to the edge port on the bind address and sends `Host: <host>`.
    """
    return f"http://{host}{path}"


class _LabTransport(httpx.HTTPTransport):
    """Connects every request to the local edge port, keeping the logical Host header."""

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        # Send a copy to the edge so the response still belongs to the logical URL;
        # the client's cookie jar then keeps cookies under the lab hostname.
        headers = request.headers.copy()
        headers["Host"] = request.url.host
        sent = httpx.Request(request.method, request.url.copy_with(host=_bind_host(), port=int(_http_port())),
                             headers=headers, stream=request.stream, extensions=request.extensions)
        response = super().handle_request(sent)
        response.request = request
        return response


def _seed() -> str | None:
    from lab.flags import load_state
    state = load_state()
    return state.seed if state else None


def db_password(role: str) -> str:
    """The running lab's password for a database role (derived from its seed, as `lab up` does)."""
    from lab.lifecycle import db_password as derive
    seed = _seed()
    assert seed, "no runtime state; start the lab with `lab up`"
    return derive(role, seed)


def persona(name: str) -> dict[str, str]:
    """A simulated person's account: username, email and the running lab's per-seed password."""
    from lab.lifecycle import persona_password
    from seed.northgate import PERSONAS
    seed = _seed()
    assert seed, "no runtime state; start the lab with `lab up`"
    return {**PERSONAS[name], "password": persona_password(name, seed)}


def service_secret(name: str) -> str:
    """A per-seed service secret of the running lab (as `lab up` passes it)."""
    from lab.lifecycle import service_env
    seed = _seed()
    assert seed, "no runtime state; start the lab with `lab up`"
    return service_env(seed)[name]


def api_token(username: str) -> str:
    """A staff account's per-seed spreadsheet API token in the running lab (as `lab up` derives it)."""
    from lab.lifecycle import api_token as derive
    seed = _seed()
    assert seed, "no runtime state; start the lab with `lab up`"
    return derive(username, seed)


PUBLISHED_REFEREE = "ghcr.io/tmhsdigital/vulnlab-referee:"


def _published_tag() -> str | None:
    """Image tag when the running lab uses the published image names (`lab up` without --build), else None."""
    try:
        out = subprocess.run(["docker", "inspect", "--format", "{{.Config.Image}}", "vulnlab-referee-1"],
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    image = out.stdout.strip()
    return image[len(PUBLISHED_REFEREE):] if out.returncode == 0 and image.startswith(PUBLISHED_REFEREE) else None


def _compose(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    # Same database variables as `lab up`, so one-off containers (run/exec) see the lab's config.
    from lab.lifecycle import IMAGES_FILE, db_env, persona_env, persona_names, seeder_env, service_env, tag_env
    seed = _seed()
    env = {**os.environ, **(db_env(seed) if seed else {}), **(service_env(seed) if seed else {}),
           **(persona_env(seed, persona_names()) if seed else {}), **(tag_env(seed) if seed else {}),
           **(seeder_env(seed) if seed else {})}
    files = [ROOT / "compose" / f for f in COMPOSE_FILES]
    tag = _published_tag()
    if tag:
        # One-off containers use the same published images as the running lab (no local build).
        from lab.images import digest_env
        files.append(ROOT / IMAGES_FILE)
        env["LAB_VERSION"] = tag
        env.update(digest_env())
    argv = ["docker", "compose", "--project-name", "vulnlab"]
    for f in files:
        argv += ["-f", str(f)]
    for profile in ("northgate", "attacker"):
        argv += ["--profile", profile]
    return subprocess.run([*argv, *args], capture_output=True, text=True, check=check, timeout=120, env=env)


@pytest.fixture(scope="session")
def http():
    """A real httpx.Client. Use with lab_url(host, path); requests reach the edge with the
    right Host header. Redirects are not followed."""
    with httpx.Client(transport=_LabTransport(), timeout=10, follow_redirects=False) as client:
        yield client


@pytest.fixture(scope="session")
def referee() -> str:
    return f"http://{_bind_host()}:{os.environ.get('LAB_REFEREE_PORT') or '8099'}"


@pytest.fixture(scope="session")
def mailbox():
    """Callable returning the messages Mailpit holds, read through the container."""

    def read() -> list[dict]:
        out = _compose("exec", "-T", "ns-mail", "wget", "-q", "-O", "-",
                       "http://mail-console.mgmt:8025/api/v1/messages").stdout
        return json.loads(out).get("messages", [])

    return read


@pytest.fixture(scope="session")
def run_persona():
    """Trigger a scripted persona via the victims hook (available once the hook service exists)."""

    def run(name: str) -> httpx.Response:
        port = os.environ.get("LAB_HOOKS_PORT") or "8098"
        return httpx.post(f"http://{_bind_host()}:{port}/run/{name}", timeout=120)

    return run


@pytest.fixture(scope="session")
def in_attacker():
    def run(cmd: list[str]) -> subprocess.CompletedProcess:
        return _compose("exec", "-T", "attacker", *cmd, check=False)

    return run
