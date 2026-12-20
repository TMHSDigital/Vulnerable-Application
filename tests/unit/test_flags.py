import json
import re

import pytest

from lab import flags
from lab.answers import AnswerKey, Objective, Proof, Vuln
from lab.errors import LabError
from lab.flags import RuntimeState, flag_for, load_state, new_seed, save_state, write_service_flags


def _vuln(vid, service, kind="flag", decoy=False):
    return Vuln(id=vid, title=vid, service=service, cls="sqli", cwe=89, tier=1, locations=[],
                proof=Proof(kind, f"FLAG-{vid}", service), decoy=decoy)


def test_new_seed_is_32_hex():
    assert re.fullmatch(r"[0-9a-f]{32}", new_seed())
    assert new_seed() != new_seed()


def test_flag_format():
    assert re.match(r"^LAB\{[0-9a-f]{24}\}$", flag_for(new_seed(), "FLAG-EX-001"))


def test_flag_deterministic():
    assert flag_for("a" * 32, "R") == flag_for("a" * 32, "R")
    assert flag_for("a" * 32, "R") != flag_for("a" * 32, "S")


def test_flag_differs_per_seed():
    assert flag_for("a" * 32, "R") != flag_for("b" * 32, "R")


def test_service_isolation(tmp_path):
    key = AnswerKey(
        vulns={"EX-001": _vuln("EX-001", "shop"), "EX-002": _vuln("EX-002", "staff"),
               "EX-003": _vuln("EX-003", "shop", kind="tripwire"),
               "EX-004": _vuln("EX-004", "shop", decoy=True)},
        objectives={"OBJ-EX": Objective("OBJ-EX", "o", "t", Proof("flag", "FLAG-OBJ", "staff"))},
    )
    out = tmp_path / "flags"
    out.mkdir()
    (out / "stale.json").write_text("{}")
    result = write_service_flags(key, "a" * 32, out)
    assert json.loads((out / "shop.json").read_text()) == {"FLAG-EX-001": flag_for("a" * 32, "FLAG-EX-001")}
    assert set(json.loads((out / "staff.json").read_text())) == {"FLAG-EX-002", "FLAG-OBJ"}
    assert not (out / "stale.json").exists()
    assert set(result) == {"shop", "staff"}


def test_state_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(flags, "runtime_dir", lambda: tmp_path)
    assert load_state() is None
    s = RuntimeState("a" * 32, "web", None, "2026-01-01T00:00:00+00:00", "host")
    save_state(s)
    assert json.loads((tmp_path / "state.json").read_text())["mode_arg"] is None
    assert load_state() == s


def test_state_invalid_json(tmp_path, monkeypatch):
    monkeypatch.setattr(flags, "runtime_dir", lambda: tmp_path)
    (tmp_path / "state.json").write_text("{nope")
    with pytest.raises(LabError, match="state.json"):
        load_state()
