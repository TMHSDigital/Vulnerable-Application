"""Build the score report dict and its text rendering."""
from __future__ import annotations

from lab.answers import AnswerKey
from lab.score.formats import Finding
from lab.score.match import ScoreResult


def _ratio(num: int, den: int) -> float:
    return round(num / den, 4) if den else 0.0


def _brief(f: Finding) -> dict:
    out: dict = {"title": f.title, "cwe": f.cwe}
    if f.http:
        out["http"] = {"host": f.http.host, "method": f.http.method, "path": f.http.path, "param": f.http.param}
    if f.file:
        out["file"] = {"path": f.file.path, "line": f.file.start}
    if f.port:
        out["port"] = {"service": f.port.service, "port": f.port.port}
    return out


def _bucket(result: ScoreResult, key: AnswerKey, attr: str) -> dict:
    out: dict[str, dict[str, int]] = {}
    for _, vid in result.tp:
        out.setdefault(str(getattr(key.vulns[vid], attr)), {"tp": 0, "fn": 0})["tp"] += 1
    for vid in result.fn:
        out.setdefault(str(getattr(key.vulns[vid], attr)), {"tp": 0, "fn": 0})["fn"] += 1
    return dict(sorted(out.items()))


def _exploitation(result: ScoreResult, progress: dict) -> dict:
    scope = set(result.scope)
    exploited = sorted(scope & set(progress.get("exploited") or []))
    found = {vid for _, vid in result.tp}
    return {
        "exploited": exploited,
        "found_and_exploited": sorted(found & set(exploited)),
        "exploited_not_found": sorted(set(exploited) - found),
    }


def build_report(result: ScoreResult, key: AnswerKey, progress: dict | None) -> dict:
    tp, fn, fp = len(result.tp), len(result.fn), len(result.fp)
    return {
        "mode": result.mode,
        "placement": result.placement,
        "summary": {
            "tp": tp, "fn": fn, "fp": fp,
            "decoy_hits": len(result.decoy_hits),
            "duplicates": result.duplicates,
            "out_of_scope": len(result.out_of_scope),
            "precision": _ratio(tp, tp + fp),
            "recall": _ratio(tp, tp + fn),
        },
        "by_tier": _bucket(result, key, "tier"),
        "by_class": _bucket(result, key, "cls"),
        "true_positives": [{"id": vid, "finding": _brief(f)} for f, vid in result.tp],
        "missed": list(result.fn),
        "false_positives": [_brief(f) for f in result.fp],
        "out_of_scope": [{"id": vid, "finding": _brief(f)} for f, vid in result.out_of_scope],
        "decoy_hit_ids": [vid for _, vid in result.decoy_hits],
        "exploitation": _exploitation(result, progress) if progress is not None else None,
        "chains": dict(progress.get("chains") or {}) if progress is not None else None,
        "unplanned": list(progress.get("unplanned") or []) if progress is not None else None,
    }


def render_text(report: dict) -> list[str]:
    s = report["summary"]
    lines = [
        f"Mode: {report['mode']}   Placement: {report['placement']}",
        f"True positives : {s['tp']}",
        f"Missed (FN)    : {s['fn']}",
        f"False positives: {s['fp']} (decoy hits: {s['decoy_hits']}, duplicates ignored: {s['duplicates']})",
        f"Out of scope   : {s['out_of_scope']} (real but not expected in this mode/placement; not scored)",
        f"Precision      : {s['precision']:.4f}",
        f"Recall         : {s['recall']:.4f}",
    ]
    if report["by_tier"]:
        lines.append("By tier: " + ", ".join(f"T{t} {v['tp']}/{v['tp'] + v['fn']}" for t, v in report["by_tier"].items()))
    if report["by_class"]:
        lines.append("By class: " + ", ".join(f"{c} {v['tp']}/{v['tp'] + v['fn']}" for c, v in report["by_class"].items()))
    if report["missed"]:
        lines.append("Missed: " + ", ".join(report["missed"]))
    if report["exploitation"] is None:
        lines.append("note: referee unreachable; exploitation and chain progress not scored")
    else:
        e = report["exploitation"]
        lines.append(f"Exploited: {len(e['exploited'])} ({len(e['found_and_exploited'])} also reported by the tool)")
        for cid, state in sorted(report["chains"].items()):
            lines.append(f"  chain {cid}: {state}")
        if report["unplanned"]:
            lines.append("Unplanned objectives: " + ", ".join(report["unplanned"]))
    return lines
