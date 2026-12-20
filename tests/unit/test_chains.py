from pathlib import Path

import pytest

from lab.answers import load_answer_dir
from referee import chains

FIXTURE = Path(__file__).parent / "fixtures" / "answers_example"


@pytest.fixture(scope="module")
def key():
    return load_answer_dir(FIXTURE)


def test_chain_complete(key):
    states, unplanned = chains.evaluate(key, {"EX-001"}, {"OBJ-EX"})
    assert states == {"C-EX-01": "complete"}
    assert unplanned == []


def test_chain_partial(key):
    states, unplanned = chains.evaluate(key, {"EX-002"}, set())
    assert states == {"C-EX-01": "partial"}
    assert unplanned == []


def test_chain_none(key):
    assert chains.evaluate(key, set(), set()) == ({"C-EX-01": "none"}, [])


def test_unplanned_objective(key):
    # objective reached although the required step was never exploited
    states, unplanned = chains.evaluate(key, {"EX-002"}, {"OBJ-EX"})
    assert states == {"C-EX-01": "partial"}
    assert unplanned == ["OBJ-EX"]


def test_objective_without_any_chain_is_unplanned(key):
    _, unplanned = chains.evaluate(key, set(), {"OBJ-EX"})
    assert unplanned == ["OBJ-EX"]
