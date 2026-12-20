import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from lab import answers, referee_client
from lab.cli import main
from lab.errors import LabError
from lab.score.formats import Finding, normalize_path, parse_report
from lab.score.match import match
from lab.score.report import build_report
from lab.answers import FileLoc, HttpLoc, PortLoc

HERE = Path(__file__).parent
KEY_DIR = HERE / "fixtures" / "answers_example"
REPORTS = HERE / "fixtures" / "reports"


@pytest.fixture
def key():
    return answers.load_answer_dir(KEY_DIR)


def report(name):
    return (REPORTS / name).read_bytes()


def file_finding(line, cwe=89, path="services/demo/app.py"):
    return Finding(cwe=cwe, title="t", service="demo", file=FileLoc(path, line, line))


def test_sarif_tp(key):
    res = match(parse_report(report("example.sarif"), "sarif"), key, "full", "attached")
    assert [v for _, v in res.tp] == ["EX-001"]
    assert res.fn == ["EX-002"]
    assert len(res.fp) == 1


def test_generic_json_tp(key):
    res = match(parse_report(report("example.json"), "auto"), key, "full", "attached")
    assert sorted(v for _, v in res.tp) == ["EX-001", "EX-002"]
    assert res.fn == [] and len(res.fp) == 1


def test_decoy_counts_as_fp(key):
    decoy = answers.Vuln(
        id="EX-D1", title="decoy", service="demo", cls="sqli", cwe=89, tier=1,
        locations=[FileLoc("services/demo/safe.py", 5, 6)], proof=answers.Proof("none"),
        requires_mode=["full"], placements=["attached"], decoy=True)
    key.vulns["EX-D1"] = decoy
    res = match([file_finding(6, path="services/demo/safe.py")], key, "full", "attached")
    assert [v for _, v in res.decoy_hits] == ["EX-D1"]
    assert len(res.fp) == 1 and res.tp == []
    assert "EX-D1" not in res.fn
    data = build_report(res, key, None)
    assert data["summary"]["decoy_hits"] == 1 and data["summary"]["fp"] == 1


def test_finding_matching_real_and_decoy_is_tp(key):
    key.vulns["EX-D1"] = answers.Vuln(
        id="EX-D1", title="decoy", service="demo", cls="sqli", cwe=89, tier=1,
        locations=[FileLoc("services/demo/app.py", 10, 12)], proof=answers.Proof("none"), decoy=True)
    res = match([file_finding(11)], key, "full", "attached")
    assert [v for _, v in res.tp] == ["EX-001"] and res.decoy_hits == [] and res.fp == []


def test_out_of_mode_not_fn(key):
    res = match([], key, "web", "attached")
    assert res.fn == ["EX-002"]  # EX-001 only runs in full/vuln
    assert match([], key, "full", "attached").fn == ["EX-001", "EX-002"]


def test_placement_scoping(key):
    assert match([], key, "full", "host").fn == ["EX-002"]
    assert match([], key, "full", "attached").fn == ["EX-001", "EX-002"]
    with pytest.raises(LabError, match="placement"):
        match([], key, "full", "moon")


def test_target_and_vuln_modes(key):
    assert match([], key, "target:other", "attached").fn == []
    assert match([], key, "target:demo", "attached").fn == ["EX-002"]  # EX-001 has no target mode
    assert match([], key, "vuln:EX-002", "attached").fn == ["EX-002"]
    with pytest.raises(LabError, match="unknown vulnerability"):
        match([], key, "vuln:NOPE", "attached")
    with pytest.raises(LabError, match="unknown mode"):
        match([], key, "bogus", "attached")


@pytest.mark.parametrize("raw", [
    "file:///E:/Work/Vulnerable-Application/services/demo/a.js",
    "file:///E:/Work/My%20Repos/services/x/services/demo/a.js",
    "E:\\Work\\Vulnerable-Application\\Services\\demo\\a.js",
    "/src/services/demo/a.js",
    "services/demo/a.js",
    "./services\\demo/a.js",
    "file://localhost/c:/r/services/demo/a.js",
])
def test_windows_and_file_uri_paths(raw):
    assert normalize_path(raw) == "services/demo/a.js"


@pytest.mark.parametrize("raw", ["", "src/app.py", "file:///E:/x/app.py", "services", "/a/services/"])
def test_normalize_path_none(raw):
    assert normalize_path(raw) is None


def test_windows_sarif_matches(key):
    findings = parse_report(report("windows_paths.sarif"), "auto")
    assert [f.file.path for f in findings] == ["services/demo/app.py"] * 2
    res = match(findings, key, "full", "attached")
    assert [v for _, v in res.tp] == ["EX-001"]
    assert len(res.fp) == 1 and res.duplicates == 0  # second finding is CWE 79, not 89


def test_finding_without_location_is_fp_not_crash(key):
    findings = parse_report(report("no_locations.sarif"), "auto")
    assert len(findings) == 2 and findings[0].cwe == 89
    res = match(findings, key, "full", "attached")
    assert res.tp == [] and len(res.fp) == 2


def test_missing_cwe_exact_location_tp(key):
    assert [v for _, v in match([file_finding(11, cwe=None)], key, "full", "attached").tp] == ["EX-001"]
    assert match([file_finding(14, cwe=None)], key, "full", "attached").tp == []  # slack needs a CWE
    assert [v for _, v in match([file_finding(14)], key, "full", "attached").tp] == ["EX-001"]
    assert match([file_finding(20)], key, "full", "attached").tp == []
    assert match([file_finding(11, cwe=79)], key, "full", "attached").tp == []


def test_duplicate_findings_count_once(key):
    res = match([file_finding(10), file_finding(11), file_finding(12)], key, "full", "attached")
    assert len(res.tp) == 1 and res.duplicates == 2 and res.fp == []
    data = build_report(res, key, None)
    assert data["summary"]["duplicates"] == 2


def test_http_matching(key):
    key.vulns["EX-001"].locations = [HttpLoc("demo.example.test", "GET", "/items/{id}", "q")]

    def http(url, method="GET", param="q", cwe=89):
        f = parse_report(json.dumps({"findings": [dict(cwe=cwe, url=url, method=method, param=param)]}).encode())[0]
        return match([f], key, "full", "attached").tp

    assert http("http://demo.example.test:9/items/42/?a=1")
    assert http("demo.example.test/items/42", method="")
    assert not http("http://demo.example.test/items/42/extra")
    assert not http("http://demo.example.test/items/42", method="POST")
    assert not http("http://demo.example.test/items/42", param="z")
    assert not http("http://other.example.test/items/42")
    assert not http("/items/42")


def test_http_service_from_host_map(key, monkeypatch):
    monkeypatch.setattr("lab.score.formats.service_for_host", lambda h: "demo" if h == "app.example.test" else None)
    monkeypatch.setattr("lab.score.match.service_for_host", lambda h: "demo" if h == "app.example.test" else None)
    key.vulns["EX-001"].locations = [HttpLoc("alias.example.test", "GET", "/a", None)]
    f = parse_report(json.dumps({"findings": [{"cwe": 89, "url": "http://app.example.test:8080/a"}]}).encode())[0]
    assert f.service == "demo"
    assert match([f], key, "full", "attached").tp


def test_port_matching(key):
    f = parse_report(json.dumps({"findings": [{"cwe": 79, "host": "demo", "port": 9}]}).encode())[0]
    assert match([f], key, "full", "attached").tp == []


def test_sarif_cwe_sources():
    doc = {"version": "2.1.0", "runs": [{"tool": {"driver": {"rules": [
        {"id": "a", "relationships": [{"target": {"id": "89", "toolComponent": {"name": "CWE"}}}]},
        {"id": "b", "properties": {"cwe": 79}}, {"id": "CWE-22"}]}},
        "results": [
            {"ruleId": "a", "message": {"text": "m"}},
            {"ruleId": "b", "message": {"text": "m"}},
            {"ruleId": "CWE-22", "message": {"text": "m"}},
            {"ruleId": "zz", "message": {"text": "m"}, "taxa": [{"id": "CWE-94"}]},
            {"ruleId": "zz", "message": {"text": "m"}, "properties": {"tags": ["cwe-352"]}},
            {"ruleId": "zz", "message": {"text": "m"}, "ruleIndex": 1},
            {"ruleId": "zz", "message": {"text": "m"}}]}]}
    got = [f.cwe for f in parse_report(json.dumps(doc).encode(), "sarif")]
    assert got == [89, 79, 22, 94, 352, 79, None]


def test_sarif_http_properties(monkeypatch):
    monkeypatch.setattr("lab.score.formats.service_for_host", lambda h: "demo")
    doc = {"version": "2.1.0", "runs": [{"tool": {"driver": {}}, "results": [
        {"ruleId": "CWE-89", "message": {"text": "m"},
         "locations": [{"properties": {"url": "http://app.example.test/x", "method": "post", "param": "p"}}]}]}]}
    f = parse_report(json.dumps(doc).encode())[0]
    assert (f.http.host, f.http.method, f.http.path, f.http.param, f.service) == \
        ("app.example.test", "POST", "/x", "p", "demo")


@pytest.mark.parametrize("data,msg", [
    (b"{nope", "not valid JSON"),
    (b"[]", "cannot detect"),
    (b'{"version": "2.0.0", "runs": []}', "not SARIF 2.1.0"),
    (b'{"tool": "x"}', "cannot detect"),
])
def test_malformed_reports(data, msg):
    with pytest.raises(LabError, match=msg):
        parse_report(data, "auto")


def test_forced_format_errors():
    with pytest.raises(LabError, match="not SARIF 2.1.0"):
        parse_report(b'{"findings": []}', "sarif")
    with pytest.raises(LabError, match="'findings'"):
        parse_report(b'{"runs": []}', "json")
    with pytest.raises(LabError, match=r"findings\[0\]"):
        parse_report(b'{"findings": [3]}', "json")


def test_utf8_bom_tolerated():
    assert parse_report(b"\xef\xbb\xbf" + b'{"findings": []}') == []


def test_ratios_and_buckets(key):
    res = match([file_finding(11), file_finding(99, cwe=1)], key, "full", "attached")
    data = build_report(res, key, None)
    assert data["summary"] == {"tp": 1, "fn": 1, "fp": 1, "decoy_hits": 0, "duplicates": 0, "out_of_scope": 0,
                               "precision": 0.5, "recall": 0.5}
    assert data["by_tier"] == {"1": {"tp": 1, "fn": 0}, "2": {"tp": 0, "fn": 1}}
    assert data["by_class"] == {"sqli": {"tp": 1, "fn": 0}, "xss": {"tp": 0, "fn": 1}}
    empty = build_report(match([], key, "vuln:EX-002", "attached"), key, None)["summary"]
    assert (empty["precision"], empty["recall"]) == (0.0, 0.0)


def test_exploitation_from_progress(key):
    res = match([file_finding(11)], key, "full", "attached")
    prog = {"exploited": ["EX-001", "EX-002", "NOT-IN-KEY"], "chains": {"C-EX-01": "partial"}, "unplanned": ["OBJ-X"]}
    data = build_report(res, key, prog)
    assert data["exploitation"] == {"exploited": ["EX-001", "EX-002"], "found_and_exploited": ["EX-001"],
                                    "exploited_not_found": ["EX-002"]}
    assert data["chains"] == {"C-EX-01": "partial"} and data["unplanned"] == ["OBJ-X"]


@pytest.fixture
def cli(monkeypatch, tmp_path, key):
    monkeypatch.setattr("lab.cli.sealing.load_sealed_answers", lambda: key)
    monkeypatch.setattr("lab.cli.flags.load_state", lambda: None)
    return tmp_path


def test_referee_unreachable_exploitation_null(cli, monkeypatch):
    def down(url=None):
        raise LabError(referee_client.DOWN)

    monkeypatch.setattr(referee_client, "progress", down)
    out = cli / "score.json"
    res = CliRunner().invoke(main, ["score", str(REPORTS / "example.sarif"), "--mode", "full",
                                    "--placement", "attached", "--out", str(out)])
    assert res.exit_code == 0, res.output
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["exploitation"] is None and data["chains"] is None and data["unplanned"] is None
    assert res.output.count("referee unreachable") == 1
    assert list(data) == sorted(data)


def test_cli_with_referee_and_default_scope(cli, monkeypatch):
    monkeypatch.setattr(referee_client, "progress", lambda url=None: {
        "exploited": ["EX-001"], "chains": {"C-EX-01": "complete"}, "unplanned": []})
    res = CliRunner().invoke(main, ["score", str(REPORTS / "example.json"), "--placement", "attached"])
    assert res.exit_code == 0, res.output
    assert "Precision" in res.output and "chain C-EX-01: complete" in res.output
    assert "referee unreachable" not in res.output
    assert not list(cli.iterdir())  # no --out, nothing written


def test_cli_malformed_report(cli, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{oops", encoding="utf-8")
    res = CliRunner().invoke(main, ["score", str(bad)])
    assert res.exit_code != 0 and "not valid JSON" in res.output


def test_out_of_scope_match_is_not_fp(key):
    res = match([file_finding(11)], key, "web", "attached")  # EX-001 is real but not in web mode
    assert res.fp == [] and res.tp == [] and [v for _, v in res.out_of_scope] == ["EX-001"]
    data = build_report(res, key, None)
    assert data["summary"]["out_of_scope"] == 1 and data["summary"]["fp"] == 0
    assert data["summary"]["precision"] == 0.0 and data["summary"]["recall"] == 0.0
    assert match([file_finding(11)], key, "full", "host").out_of_scope  # placement hides it too


def test_out_of_scope_decoy(key):
    key.vulns["EX-D1"] = answers.Vuln(
        id="EX-D1", title="d", service="demo", cls="sqli", cwe=89, tier=1,
        locations=[FileLoc("services/demo/safe.py", 5, 6)], proof=answers.Proof("none"),
        requires_mode=["full"], placements=["attached"], decoy=True)
    f = file_finding(5, path="services/demo/safe.py")
    res = match([f], key, "web", "attached")
    assert [v for _, v in res.out_of_scope] == ["EX-D1"] and res.fp == [] and res.decoy_hits == []
    assert len(match([f], key, "full", "attached").decoy_hits) == 1


@pytest.mark.parametrize("order", [(13, 10), (10, 13)])
def test_adjacent_vulns_full_matching(key, order):
    key.vulns["EX-A"] = answers.Vuln(
        id="EX-A", title="a", service="demo", cls="sqli", cwe=89, tier=1,
        locations=[FileLoc("services/demo/adj.py", 10, 12)], proof=answers.Proof("none"),
        requires_mode=["full"], placements=["attached"])
    key.vulns["EX-B"] = answers.Vuln(
        id="EX-B", title="b", service="demo", cls="sqli", cwe=89, tier=1,
        locations=[FileLoc("services/demo/adj.py", 14, 16)], proof=answers.Proof("none"),
        requires_mode=["full"], placements=["attached"])
    res = match([file_finding(n, path="services/demo/adj.py") for n in order], key, "full", "attached")
    assert sorted(v for _, v in res.tp) == ["EX-A", "EX-B"]
    assert res.duplicates == 0 and "EX-A" not in res.fn and "EX-B" not in res.fn


@pytest.mark.parametrize("args, state_placement, expected", [
    (["--placement", "attacker"], "internal", "Placement scope: attacker (from --placement)"),
    ([], "internal", "Placement scope: internal (recorded by `lab up`/`lab attach`"),
    ([], None, "Placement scope: host (default; no running lab)"),
])
def test_score_prints_the_placement_scope(cli, monkeypatch, args, state_placement, expected):
    from lab.flags import RuntimeState

    state = None if state_placement is None else RuntimeState(seed="s", mode="web", mode_arg=None,
                                                               started_at="t", placement=state_placement)
    monkeypatch.setattr("lab.cli.flags.load_state", lambda: state)
    monkeypatch.setattr(referee_client, "progress", lambda url=None: {"exploited": [], "chains": {}, "unplanned": []})
    res = CliRunner().invoke(main, ["score", str(REPORTS / "example.json"), "--mode", "full", *args])
    assert res.exit_code == 0, res.output
    assert expected in res.output
