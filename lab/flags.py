"""Per-reset flags and runtime state."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from dataclasses import asdict, dataclass
from pathlib import Path

from lab.answers import AnswerKey
from lab.errors import LabError
from lab.paths import runtime_dir


@dataclass
class RuntimeState:
    seed: str
    mode: str
    mode_arg: str | None
    started_at: str
    placement: str


def new_seed() -> str:
    return secrets.token_hex(16)


def flag_for(seed: str, ref: str) -> str:
    digest = hmac.new(seed.encode("utf-8"), ref.encode("utf-8"), hashlib.sha256).hexdigest()
    return "LAB{" + digest[:24] + "}"


def _state_path() -> Path:
    return runtime_dir() / "state.json"


def load_state() -> RuntimeState | None:
    path = _state_path()
    if not path.exists():
        return None
    try:
        return RuntimeState(**json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError) as exc:
        raise LabError(f"{path}: unreadable runtime state: {exc}") from exc


def save_state(state: RuntimeState) -> None:
    _state_path().write_text(json.dumps(asdict(state), indent=2, sort_keys=True), encoding="utf-8")


def _flag_proofs(key: AnswerKey):
    for v in key.vulns.values():
        if not v.decoy:
            yield v.proof
    for o in key.objectives.values():
        yield o.proof


def write_service_flags(key: AnswerKey, seed: str, out: Path) -> dict[str, dict[str, str]]:
    per_service: dict[str, dict[str, str]] = {}
    for proof in _flag_proofs(key):
        if proof.kind != "flag" or not proof.ref or not proof.service:
            continue
        per_service.setdefault(proof.service, {})[proof.ref] = flag_for(seed, proof.ref)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for stale in out.glob("*.json"):
        stale.unlink()
    for service, flags in per_service.items():
        (out / f"{service}.json").write_text(json.dumps(flags, indent=2, sort_keys=True), encoding="utf-8")
    return per_service
