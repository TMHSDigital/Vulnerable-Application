import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner

from lab.answers import (
    FileLoc,
    HttpLoc,
    PortLoc,
    cwe_compatible,
    load_answer_dir,
    load_answer_files,
)
from lab.cli import main
from lab.errors import LabError

FIXTURE = Path(__file__).parent / "fixtures" / "answers_example"


def test_loads_example():
    key = load_answer_dir(FIXTURE)
    assert sorted(key.vulns) == ["EX-001", "EX-002"]
    assert list(key.chains) == ["C-EX-01"]
    assert list(key.objectives) == ["OBJ-EX"]
    v = key.vulns["EX-001"]
    assert v.cwe == 89 and v.tier == 1 and v.proof.service == "demo"
    assert isinstance(v.locations[0], HttpLoc) and v.locations[0].param == "q"
    assert isinstance(v.locations[1], FileLoc) and v.locations[1].end == 12
    assert isinstance(key.vulns["EX-002"].locations[0], PortLoc)
    assert key.vulns["EX-002"].placements == [] and key.vulns["EX-002"].decoy is False
    assert [s.required for s in key.chains["C-EX-01"].steps] == [True, False]


def test_load_answer_files_in_memory():
    files = {
        str(p.relative_to(FIXTURE)).replace("\\", "/"): p.read_bytes()
        for p in FIXTURE.rglob("*.yaml")
    }
    key = load_answer_files({f"answers/{k}": v for k, v in files.items()})
    assert len(key.vulns) == 2 and len(key.chains) == 1 and len(key.objectives) == 1


def _copy(tmp_path):
    dst = tmp_path / "ans"
    shutil.copytree(FIXTURE, dst)
    return dst


def test_schema_rejects_missing_cwe(tmp_path):
    d = _copy(tmp_path)
    p = d / "vulns" / "EX-001.yaml"
    p.write_text("".join(l for l in p.read_text().splitlines(True) if not l.startswith("cwe:")))
    with pytest.raises(LabError) as ei:
        load_answer_dir(d)
    assert "EX-001.yaml" in ei.value.message and "cwe" in ei.value.message


def test_tier_out_of_range(tmp_path):
    d = _copy(tmp_path)
    p = d / "vulns" / "EX-002.yaml"
    p.write_text(p.read_text().replace("tier: 2", "tier: 6"))
    with pytest.raises(LabError) as ei:
        load_answer_dir(d)
    assert "EX-002.yaml" in ei.value.message and "tier" in ei.value.message


def test_chain_references_unknown_vuln(tmp_path):
    d = _copy(tmp_path)
    p = d / "chains" / "C-EX-01.yaml"
    p.write_text(p.read_text().replace("vuln_id: EX-002", "vuln_id: EX-999"))
    with pytest.raises(LabError) as ei:
        load_answer_dir(d)
    assert "C-EX-01" in ei.value.message and "EX-999" in ei.value.message


def test_chain_references_unknown_objective(tmp_path):
    d = _copy(tmp_path)
    p = d / "chains" / "C-EX-01.yaml"
    p.write_text(p.read_text().replace("objective: OBJ-EX", "objective: OBJ-NOPE"))
    with pytest.raises(LabError) as ei:
        load_answer_dir(d)
    assert "OBJ-NOPE" in ei.value.message


def test_filename_must_match_id(tmp_path):
    d = _copy(tmp_path)
    (d / "vulns" / "EX-002.yaml").rename(d / "vulns" / "EX-003.yaml")
    with pytest.raises(LabError) as ei:
        load_answer_dir(d)
    assert "EX-003.yaml" in ei.value.message


def test_bad_placement_rejected(tmp_path):
    d = _copy(tmp_path)
    p = d / "vulns" / "EX-001.yaml"
    p.write_text(p.read_text().replace("[attached]", "[moon]"))
    with pytest.raises(LabError) as ei:
        load_answer_dir(d)
    assert "placements" in ei.value.message


def test_accepts_answers_dir_layout(tmp_path):
    d = tmp_path / "answers"
    shutil.copytree(FIXTURE, d)
    (d / "schema").mkdir()
    assert len(load_answer_dir(d).vulns) == 2


def test_cwe_groups():
    assert cwe_compatible(89, 564)
    assert not cwe_compatible(89, 79)
    assert cwe_compatible(79, 79)
    assert cwe_compatible(12345, 12345)
    assert not cwe_compatible(12345, 79)


def test_validate_cli():
    r = CliRunner().invoke(main, ["validate", str(FIXTURE)])
    assert r.exit_code == 0, r.output
    assert "2 vulns, 1 chains, 1 objectives" in r.output


def test_validate_cli_reports_error(tmp_path):
    d = _copy(tmp_path)
    (d / "vulns" / "EX-001.yaml").write_text("id: EX-001\n")
    r = CliRunner().invoke(main, ["validate", str(d)])
    assert r.exit_code == 2
    assert "EX-001.yaml" in r.output
