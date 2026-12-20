"""Answer-key models, schema validation and loading."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Literal

import yaml
from jsonschema import Draft202012Validator

from lab.errors import LabError
from lab.paths import repo_root

PLACEMENTS = ("host", "attacker", "attached", "internal")
MODES = ("full", "northgate", "web", "target", "vuln")
_KINDS = {"vulns": "vuln", "chains": "chain", "objectives": "objective"}
# Answer-root directories that hold other (non-key) material and are not parsed here.
_OTHER_DIRS = ("exploits", "tripwires", "schema")


@dataclass
class HttpLoc:
    host: str
    method: str
    path: str
    param: str | None = None


@dataclass
class FileLoc:
    path: str
    start: int
    end: int


@dataclass
class PortLoc:
    service: str
    port: int
    proto: str


@dataclass
class Proof:
    kind: Literal["flag", "tripwire", "none"]
    ref: str | None = None
    service: str | None = None
    placement_hint: str | None = None


@dataclass
class Vuln:
    id: str
    title: str
    service: str
    cls: str
    cwe: int
    tier: int
    locations: list[HttpLoc | FileLoc | PortLoc]
    proof: Proof
    requires_mode: list[str] = field(default_factory=list)
    placements: list[str] = field(default_factory=list)
    decoy: bool = False
    requires_services: list[str] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)


@dataclass
class ChainStep:
    vuln_id: str
    required: bool = True


@dataclass
class Chain:
    id: str
    title: str
    tier: int
    steps: list[ChainStep]
    objective: str
    requires_mode: list[str] = field(default_factory=list)


@dataclass
class Objective:
    id: str
    org: str
    title: str
    proof: Proof


@dataclass
class AnswerKey:
    vulns: dict[str, Vuln] = field(default_factory=dict)
    chains: dict[str, Chain] = field(default_factory=dict)
    objectives: dict[str, Objective] = field(default_factory=dict)


def _schema_dir() -> Path:
    return repo_root() / "answers" / "schema"


@lru_cache(maxsize=None)
def _validator(kind: str) -> Draft202012Validator:
    schema = json.loads((_schema_dir() / f"{kind}.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def _proof(d: dict) -> Proof:
    return Proof(d["kind"], d.get("ref"), d.get("service"), d.get("placement_hint"))


def _loc(d: dict) -> HttpLoc | FileLoc | PortLoc:
    if d["type"] == "http":
        return HttpLoc(d["host"], d["method"], d["path"], d.get("param"))
    if d["type"] == "file":
        return FileLoc(d["path"], d["start"], d["end"])
    return PortLoc(d["service"], d["port"], d["proto"])


def _build(kind: str, d: dict):
    if kind == "vuln":
        return Vuln(
            id=d["id"], title=d["title"], service=d["service"], cls=d["cls"],
            cwe=d["cwe"], tier=d["tier"], locations=[_loc(x) for x in d["locations"]],
            proof=_proof(d["proof"]), requires_mode=list(d.get("requires_mode", [])),
            placements=list(d.get("placements", [])), decoy=d.get("decoy", False),
            requires_services=list(d.get("requires_services", [])),
            hints=list(d.get("hints", [])),
        )
    if kind == "chain":
        return Chain(
            id=d["id"], title=d["title"], tier=d["tier"],
            steps=[ChainStep(s["vuln_id"], s.get("required", True)) for s in d["steps"]],
            objective=d["objective"], requires_mode=list(d.get("requires_mode", [])),
        )
    return Objective(d["id"], d["org"], d["title"], _proof(d["proof"]))


def _describe(err) -> str:
    where = ".".join(str(p) for p in err.absolute_path)
    if err.validator == "required":
        return f"missing required field '{err.message.split(chr(39))[1]}'" + (f" in {where}" if where else "")
    return f"{where or 'document'}: {err.message}"


def _parse(name: str, kind: str, raw: bytes):
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise LabError(f"{name}: invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise LabError(f"{name}: expected a mapping at top level")
    errors = sorted(_validator(kind).iter_errors(data), key=lambda e: list(e.absolute_path))
    if errors:
        raise LabError(f"{name}: {_describe(errors[0])}")
    stem = PurePosixPath(name).stem
    if data["id"] != stem:
        raise LabError(f"{name}: id '{data['id']}' does not match file name")
    return _build(kind, data)


def _check_refs(key: AnswerKey) -> None:
    for chain in key.chains.values():
        for step in chain.steps:
            if step.vuln_id not in key.vulns:
                raise LabError(f"chain {chain.id}: unknown vuln id {step.vuln_id}")
        if chain.objective not in key.objectives:
            raise LabError(f"chain {chain.id}: unknown objective {chain.objective}")


def load_answer_files(files: dict[str, bytes]) -> AnswerKey:
    """Load from {repo-relative path: bytes}; the directory part picks the kind."""
    key = AnswerKey()
    for name in sorted(files):
        p = PurePosixPath(name.replace("\\", "/"))
        if p.suffix not in (".yaml", ".yml") or len(p.parts) < 2:
            continue
        sub = p.parts[-2]
        if sub in _OTHER_DIRS:
            continue
        if sub not in _KINDS:
            raise LabError(f"{name}: unrecognised directory '{sub}' (expected one of {', '.join(_KINDS)})")
        item = _parse(name, _KINDS[sub], files[name])
        target = getattr(key, sub)
        if item.id in target:
            raise LabError(f"{name}: duplicate id {item.id}")
        target[item.id] = item
    _check_refs(key)
    return key


def require_nonempty(key: AnswerKey, label: str) -> None:
    if not (key.vulns or key.chains or key.objectives):
        raise LabError(f"{label}: answer key is empty (0 vulns, 0 chains, 0 objectives)")


def load_answer_dir(path: Path) -> AnswerKey:
    path = Path(path)
    if not path.is_dir():
        raise LabError(f"answer directory not found: {path}")
    for child in sorted(path.iterdir()):
        if child.is_dir() and child.name not in _KINDS and child.name not in _OTHER_DIRS:
            if any(child.rglob("*.y*ml")):
                raise LabError(f"{child}: unrecognised directory '{child.name}' (expected one of {', '.join(_KINDS)})")
    files = {}
    for sub in _KINDS:
        for f in sorted((path / sub).glob("*.y*ml")) if (path / sub).is_dir() else []:
            files[f"{sub}/{f.name}"] = f.read_bytes()
    return load_answer_files(files)


@lru_cache(maxsize=1)
def _cwe_groups() -> tuple[frozenset[int], ...]:
    data = yaml.safe_load((_schema_dir() / "cwe-groups.yaml").read_text(encoding="utf-8"))
    return tuple(frozenset(g) for g in data["groups"].values())


def cwe_compatible(a: int, b: int) -> bool:
    if a == b:
        return True
    return any(a in g and b in g for g in _cwe_groups())
