"""Match findings against the answer key."""
from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import unquote

from lab.answers import PLACEMENTS, AnswerKey, FileLoc, HttpLoc, PortLoc, Vuln, cwe_compatible
from lab.errors import LabError
from lab.hostsmap import service_for_host
from lab.modes import resolve_mode
from lab.score.formats import Finding, normalize_path

SLACK = 3


@dataclass
class ScoreResult:
    mode: str = "full"
    placement: str = "host"
    scope: list[str] = field(default_factory=list)
    tp: list[tuple[Finding, str]] = field(default_factory=list)
    fn: list[str] = field(default_factory=list)
    fp: list[Finding] = field(default_factory=list)
    decoy_hits: list[tuple[Finding, str]] = field(default_factory=list)
    duplicates: int = 0
    out_of_scope: list[tuple[Finding, str]] = field(default_factory=list)


def parse_mode(mode: str) -> tuple[str, str | None]:
    kind, _, arg = mode.partition(":")
    if kind in ("full", "northgate", "web") and not arg:
        return kind, None
    if kind in ("target", "vuln") and arg:
        return kind, arg
    raise LabError(f"unknown mode {mode!r}; use full, northgate, web, target:<service> or vuln:<id>")


def _in_scope(v: Vuln, kind: str, arg: str | None, placement: str, services: set[str] | None) -> bool:
    if v.requires_mode and kind not in v.requires_mode:
        return False
    if v.placements and placement not in v.placements:
        return False
    if kind == "vuln":
        return v.id == arg
    if kind == "target":
        return v.service == arg and all(s in (services or set()) for s in v.requires_services)
    return True


def _segments(path: str) -> list[str]:
    return [unquote(s) for s in path.split("?")[0].split("/") if s]


def _is_template(seg: str) -> bool:
    return len(seg) > 2 and seg.startswith("{") and seg.endswith("}")


def _path_match(template: str, actual: str) -> bool:
    a, b = _segments(template), _segments(actual)
    return len(a) == len(b) and all(x == y or _is_template(x) or _is_template(y) for x, y in zip(a, b))


def _http_match(v: Vuln, loc: HttpLoc, f: Finding, exact: bool) -> bool:
    h = f.http
    if h is None or not h.host:
        return False
    if not (h.host == loc.host.lower() or (service_for_host(h.host) or "") == v.service):
        return False
    if h.method and loc.method and h.method.upper() != loc.method.upper():
        return False
    if not _path_match(loc.path, h.path):
        return False
    if h.param and loc.param and h.param != loc.param:
        return False
    if exact:
        return bool(h.method and loc.method) and (not loc.param or bool(h.param))
    return True


def _file_match(loc: FileLoc, f: Finding, exact: bool) -> bool:
    got = f.file
    if got is None or got.path.lower() != (normalize_path(loc.path) or loc.path).lower():
        return False
    if got.start <= 0:
        return not exact
    slack = 0 if exact else SLACK
    return loc.start - slack <= got.start <= loc.end + slack


def _port_match(v: Vuln, loc: PortLoc, f: Finding) -> bool:
    p = f.port
    return p is not None and p.port == loc.port and p.service in (loc.service, v.service) \
        and (not p.proto or p.proto == loc.proto)


def _location_match(v: Vuln, f: Finding, exact: bool) -> bool:
    for loc in v.locations:
        if isinstance(loc, HttpLoc) and _http_match(v, loc, f, exact):
            return True
        if isinstance(loc, FileLoc) and _file_match(loc, f, exact):
            return True
        if isinstance(loc, PortLoc) and _port_match(v, loc, f):
            return True
    return False


def _matches(v: Vuln, f: Finding) -> bool:
    if f.cwe is None:
        return _location_match(v, f, exact=True)
    return cwe_compatible(f.cwe, v.cwe) and _location_match(v, f, exact=False)


def _max_matching(adj: list[list[str]]) -> dict[str, int]:
    """Kuhn's augmenting-path matching of findings (by index) to vuln ids; deterministic."""
    owner: dict[str, int] = {}

    def augment(i: int, seen: set[str]) -> bool:
        for vid in adj[i]:
            if vid in seen:
                continue
            seen.add(vid)
            if vid not in owner or augment(owner[vid], seen):
                owner[vid] = i
                return True
        return False

    for i in range(len(adj)):
        augment(i, set())
    return owner


def match(findings: list[Finding], key: AnswerKey, mode: str, placement: str) -> ScoreResult:
    kind, arg = parse_mode(mode)
    if placement not in PLACEMENTS:
        raise LabError(f"unknown placement {placement!r}; use one of {', '.join(PLACEMENTS)}")
    services: set[str] | None = None
    if kind == "target":
        services = set(resolve_mode("target", arg, None).services or [])
    elif kind == "vuln" and arg not in key.vulns:
        raise LabError(f"unknown vulnerability id {arg}")
    scoped = [v for v in key.vulns.values() if _in_scope(v, kind, arg, placement, services)]
    real = [v for v in scoped if not v.decoy]
    in_scope_ids = {v.id for v in scoped}
    decoys = [v for v in key.vulns.values() if v.decoy and v.id in in_scope_ids]
    hidden_real = [v for v in key.vulns.values() if not v.decoy and v.id not in in_scope_ids]
    hidden_decoys = [v for v in key.vulns.values() if v.decoy and v.id not in in_scope_ids]
    result = ScoreResult(mode=mode, placement=placement, scope=sorted(v.id for v in real))
    hit_decoys: set[str] = set()
    ordered = sorted(real, key=lambda v: v.id)
    adj = [[v.id for v in ordered if _matches(v, f)] for f in findings]
    owner = _max_matching(adj)  # vuln id -> finding index
    matched = {i: vid for vid, i in owner.items()}
    counted = set(owner)
    for i, f in enumerate(findings):
        if i in matched:
            result.tp.append((f, matched[i]))
            continue
        if adj[i]:
            result.duplicates += 1
            continue
        oos = next((v for v in hidden_real if _matches(v, f)), None)
        if oos is not None:
            result.out_of_scope.append((f, oos.id))
            continue
        dhits = [v for v in decoys if _matches(v, f)]
        if dhits:
            if dhits[0].id in hit_decoys:
                result.duplicates += 1
                continue
            hit_decoys.add(dhits[0].id)
            result.decoy_hits.append((f, dhits[0].id))
        elif (oos := next((v for v in hidden_decoys if _matches(v, f)), None)) is not None:
            result.out_of_scope.append((f, oos.id))
            continue
        result.fp.append(f)
    result.fn = sorted(v.id for v in real if v.id not in counted)
    return result
