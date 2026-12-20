from pathlib import Path

import pytest

from lab import hostsmap
from lab.answers import load_answer_dir
from lab.errors import LabError
from lab.modes import resolve_mode

FIXTURE = Path(__file__).parent / "fixtures" / "answers_example"


def test_mode_target():
    plan = resolve_mode("target", "staff", None)
    assert "staff" in plan.services and "referee" in plan.services
    assert {"edge", "ns-mail"} <= set(plan.services)
    assert plan.profiles == ["northgate"]
    assert [p.name for p in plan.files] == ["base.yml", "northgate.yml"]


def test_target_requires_arg():
    with pytest.raises(LabError, match="target"):
        resolve_mode("target", None, None)


@pytest.mark.parametrize("mode", ["full", "northgate", "web"])
def test_whole_stack_modes(mode):
    plan = resolve_mode(mode, None, None)
    assert plan.services is None and plan.profiles == ["northgate"]


def test_mode_vuln_uses_answer_key():
    key = load_answer_dir(FIXTURE)
    plan = resolve_mode("vuln", "EX-001", key)
    assert "demo" in plan.services and "referee" in plan.services
    assert len(plan.services) == len(set(plan.services))


def test_vuln_needs_key_and_known_id():
    with pytest.raises(LabError):
        resolve_mode("vuln", "EX-001", None)
    with pytest.raises(LabError, match="NOPE"):
        resolve_mode("vuln", "NOPE", load_answer_dir(FIXTURE))


def test_unknown_mode():
    with pytest.raises(LabError) as exc:
        resolve_mode("bogus", None, None)
    for mode in ("full", "northgate", "web", "target", "vuln"):
        assert mode in exc.value.message


def test_hosts_lines():
    assert hostsmap.hosts_lines() == ["127.0.0.1 shop.northgate.test staff.northgate.test"]


def test_service_for_host():
    assert hostsmap.service_for_host("shop.northgate.test") == "shop"
    assert hostsmap.service_for_host("db.northgate.internal") == "ns-db"
    assert hostsmap.service_for_host("attacker.test") == "attacker"
    assert hostsmap.service_for_host("nope.test") is None
