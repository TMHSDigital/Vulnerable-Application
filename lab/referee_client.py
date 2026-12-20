"""Client for the referee service used by `lab submit`, `lab progress` and `lab up`/`reset`."""
from __future__ import annotations

import os

import click
import httpx

from lab.errors import LabError

DOWN = "referee is not running; start the lab with `lab up`"


def default_url() -> str:
    return os.environ.get("LAB_REFEREE_URL") or f"http://127.0.0.1:{os.environ.get('LAB_REFEREE_PORT') or '8099'}"


def _base(url: str | None) -> str:
    return (url or default_url()).rstrip("/")


def _detail(resp: httpx.Response) -> str:
    try:
        return str(resp.json().get("detail") or resp.text)
    except ValueError:
        return resp.text or f"HTTP {resp.status_code}"


def _check(resp: httpx.Response) -> httpx.Response:
    if resp.status_code >= 400:
        raise LabError(f"referee: {_detail(resp)}")
    return resp


def submit(flag: str, url: str | None = None) -> dict:
    try:
        resp = httpx.post(f"{_base(url)}/api/submit", json={"flag": flag}, timeout=10)
    except httpx.TransportError as exc:
        raise LabError(DOWN) from exc
    return _check(resp).json()


def progress(url: str | None = None) -> dict:
    try:
        resp = httpx.get(f"{_base(url)}/api/progress", timeout=10)
    except httpx.TransportError as exc:
        raise LabError(DOWN) from exc
    return _check(resp).json()


def reload_best_effort(url: str) -> None:
    """Tell the referee to pick up a new seed; never fails the caller."""
    try:
        _check(httpx.post(f"{url.rstrip('/')}/api/reload", timeout=2))
    except (httpx.HTTPError, LabError) as exc:
        click.echo(f"warning: could not reload the referee ({exc}); run `lab up` again if flags are rejected",
                   err=True)
