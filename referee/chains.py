"""Attack-chain progress evaluation against the answer key."""
from __future__ import annotations

from lab.answers import AnswerKey


def evaluate(key: AnswerKey, exploited: set[str], objectives: set[str]) -> tuple[dict[str, str], list[str]]:
    """Return ({chain id: complete|partial|none}, sorted unplanned objective ids).

    A chain is complete when its objective is reached and every required step is exploited,
    partial when any step is exploited, otherwise none. An objective reached without any
    complete chain targeting it is "unplanned" (a path the key did not anticipate).
    """
    states: dict[str, str] = {}
    completed_objectives: set[str] = set()
    for chain in key.chains.values():
        required = [s.vuln_id for s in chain.steps if s.required]
        if chain.objective in objectives and all(v in exploited for v in required):
            states[chain.id] = "complete"
            completed_objectives.add(chain.objective)
        elif any(s.vuln_id in exploited for s in chain.steps):
            states[chain.id] = "partial"
        else:
            states[chain.id] = "none"
    unplanned = sorted(objectives - completed_objectives)
    return states, unplanned
