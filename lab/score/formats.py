"""Parse SARIF 2.1.0 and the generic JSON finding format into Finding objects."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from urllib.parse import unquote, urlparse

from lab.answers import FileLoc, HttpLoc, PortLoc
from lab.errors import LabError
from lab.hostsmap import service_for_host

_CWE_RE = re.compile(r"cwe[-_ :/]*0*(\d+)", re.IGNORECASE)
_BARE_RE = re.compile(r"\s*0*(\d+)\s*")
FORMATS = ("auto", "sarif", "json")


@dataclass
class Finding:
    cwe: int | None = None
    title: str = ""
    service: str | None = None
    http: HttpLoc | None = None
    file: FileLoc | None = None
    port: PortLoc | None = None


def normalize_path(p: str) -> str | None:
    """Reduce any path or file URI to `services/<svc>/...` (last `services` segment), else None."""
    if not isinstance(p, str) or not p:
        return None
    if p[:5].lower() == "file:":
        parsed = urlparse(p)
        p = unquote(parsed.path)
        if parsed.netloc and parsed.netloc.lower() != "localhost":
            p = f"//{parsed.netloc}{p}"
    segs = [s for s in p.replace("\\", "/").split("/") if s]
    for i in range(len(segs) - 2, -1, -1):
        if segs[i].lower() == "services":
            return "/".join(["services", *segs[i + 1:]])
    return None


def parse_cwe(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str):
        m = _CWE_RE.search(value) or _BARE_RE.fullmatch(value)
        return int(m.group(1)) or None if m else None
    return None


def _first_cwe(values) -> int | None:
    if not isinstance(values, (list, tuple)):
        values = [values]
    for v in values:
        cwe = parse_cwe(v)
        if cwe:
            return cwe
    return None


def _as_int(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _http_from_url(url: str, method, param) -> HttpLoc | None:
    if not isinstance(url, str) or not url.strip():
        return None
    url = url.strip()
    if "://" not in url and not url.startswith("/"):
        url = "//" + url
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return HttpLoc(host, str(method or "").upper(), parsed.path or "/", param or None)


def _service_of(host: str) -> str | None:
    return service_for_host(host) if host else None


# ---------------------------------------------------------------- generic JSON

def _generic_finding(i: int, raw) -> Finding:
    if not isinstance(raw, dict):
        raise LabError(f"findings[{i}] must be an object")
    method, param = raw.get("method"), raw.get("param")
    host = str(raw.get("host") or "").strip().lower()
    finding = Finding(cwe=parse_cwe(raw.get("cwe")), title=str(raw.get("title") or ""))
    url = raw.get("url")
    if isinstance(url, str) and url.strip():
        finding.http = _http_from_url(url, method, param)
        if finding.http is not None and not finding.http.host and host:
            finding.http.host = host
        if finding.http is not None:
            finding.service = _service_of(finding.http.host)
    elif host:
        finding.service = _service_of(host) or host
        port = _as_int(raw.get("port"))
        if port:
            finding.port = PortLoc(finding.service, port, str(raw.get("proto") or "").lower())
    path = normalize_path(raw.get("file")) if raw.get("file") else None
    if path:
        line = _as_int(raw.get("line")) or 0
        finding.file = FileLoc(path, line, line)
        finding.service = finding.service or (path.split("/")[1] if path.count("/") >= 2 else None)
    return finding


def _parse_generic(data) -> list[Finding]:
    if not isinstance(data, dict) or "findings" not in data:
        raise LabError("report has no 'findings' list (expected the generic JSON format, see docs/finding-format.md)")
    items = data["findings"]
    if not isinstance(items, list):
        raise LabError("report 'findings' must be a list")
    return [_generic_finding(i, raw) for i, raw in enumerate(items)]


# ----------------------------------------------------------------------- SARIF

def _rules(run: dict) -> list[dict]:
    tool = run.get("tool") if isinstance(run.get("tool"), dict) else {}
    comps = [tool.get("driver")] + list(tool.get("extensions") or [])
    out: list[dict] = []
    for comp in comps:
        if isinstance(comp, dict):
            out.extend(r for r in comp.get("rules") or [] if isinstance(r, dict))
    return out


def _find_rule(result: dict, rules: list[dict]) -> dict:
    ref = result.get("rule") if isinstance(result.get("rule"), dict) else {}
    rule_id = result.get("ruleId") or ref.get("id")
    idx = result.get("ruleIndex", ref.get("index"))
    if rule_id:
        for r in rules:
            if r.get("id") == rule_id:
                return r
    if isinstance(idx, int) and not isinstance(idx, bool) and 0 <= idx < len(rules):
        return rules[idx]
    return {}


def _taxa_cwe(taxa) -> int | None:
    for t in taxa or []:
        if not isinstance(t, dict):
            continue
        comp = t.get("toolComponent") if isinstance(t.get("toolComponent"), dict) else {}
        tid = t.get("id")
        if "cwe" in str(comp.get("name", "")).lower() or "cwe" in str(tid).lower():
            cwe = parse_cwe(tid)
            if cwe:
                return cwe
    return None


def _props_cwe(props) -> int | None:
    if not isinstance(props, dict):
        return None
    return _first_cwe(props.get("cwe")) or _first_cwe(props.get("tags") or [])


def _sarif_cwe(result: dict, rule: dict) -> int | None:
    rels = [r.get("target") for r in rule.get("relationships") or [] if isinstance(r, dict)]
    return (
        _props_cwe(result.get("properties"))
        or _taxa_cwe(result.get("taxa"))
        or _props_cwe(rule.get("properties"))
        or _taxa_cwe(rel for rel in rels if isinstance(rel, dict))
        or _first_cwe([result.get("ruleId"), rule.get("id")])
    )


def _sarif_title(result: dict, rule: dict) -> str:
    msg = result.get("message")
    if isinstance(msg, dict) and msg.get("text"):
        return str(msg["text"])
    for key in ("shortDescription", "fullDescription"):
        d = rule.get(key)
        if isinstance(d, dict) and d.get("text"):
            return str(d["text"])
    return str(rule.get("name") or result.get("ruleId") or "")


def _resolve_uri(art: dict, bases: dict) -> str:
    uri = str(art.get("uri") or "")
    base = bases.get(art.get("uriBaseId")) if isinstance(bases, dict) else None
    if isinstance(base, dict) and base.get("uri") and not re.match(r"^(file:|[A-Za-z]:|[/\\])", uri):
        uri = str(base["uri"]).rstrip("/\\") + "/" + uri
    return uri


def _sarif_finding(result: dict, rule: dict, bases: dict) -> Finding:
    finding = Finding(cwe=_sarif_cwe(result, rule), title=_sarif_title(result, rule))
    locations = [loc for loc in result.get("locations") or [] if isinstance(loc, dict)]
    prop_sets = [result.get("properties")] + [loc.get("properties") for loc in locations]
    for props in prop_sets:
        if isinstance(props, dict) and props.get("url") and finding.http is None:
            finding.http = _http_from_url(props["url"], props.get("method"), props.get("param"))
    if finding.http is not None:
        finding.service = _service_of(finding.http.host)
    for loc in locations:
        phys = loc.get("physicalLocation") if isinstance(loc.get("physicalLocation"), dict) else {}
        art = phys.get("artifactLocation") if isinstance(phys.get("artifactLocation"), dict) else {}
        path = normalize_path(_resolve_uri(art, bases))
        if not path:
            continue
        region = phys.get("region") if isinstance(phys.get("region"), dict) else {}
        start = _as_int(region.get("startLine")) or 0
        end = _as_int(region.get("endLine")) or start
        finding.file = FileLoc(path, start, end)
        finding.service = finding.service or (path.split("/")[1] if path.count("/") >= 2 else None)
        break
    return finding


def _parse_sarif(data) -> list[Finding]:
    if not isinstance(data, dict) or data.get("version") != "2.1.0" or not isinstance(data.get("runs"), list):
        raise LabError("report is not SARIF 2.1.0 (need \"version\": \"2.1.0\" and a \"runs\" list)")
    findings: list[Finding] = []
    for run in data["runs"]:
        if not isinstance(run, dict):
            continue
        rules, bases = _rules(run), run.get("originalUriBaseIds") or {}
        for result in run.get("results") or []:
            if isinstance(result, dict):
                findings.append(_sarif_finding(result, _find_rule(result, rules), bases))
    return findings


def detect_format(data) -> str:
    if isinstance(data, dict) and "runs" in data and "findings" not in data:
        return "sarif"
    if isinstance(data, dict) and "findings" in data:
        return "json"
    if isinstance(data, dict) and "version" in data:
        return "sarif"
    raise LabError("cannot detect report format: expected SARIF 2.1.0 or a generic JSON report with 'findings'")


def parse_report(data: bytes, fmt: str = "auto") -> list[Finding]:
    if fmt not in FORMATS:
        raise LabError(f"unknown report format {fmt!r}; use one of {', '.join(FORMATS)}")
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise LabError(f"report is not valid JSON: {exc}") from exc
    if fmt == "auto":
        fmt = detect_format(doc)
    return _parse_sarif(doc) if fmt == "sarif" else _parse_generic(doc)
