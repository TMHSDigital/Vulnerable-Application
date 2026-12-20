import json
import threading
from pathlib import Path

import httpx
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from lab import flags, lifecycle, referee_client, seal
from lab.cli import main
from lab.errors import LabError
from referee import app as referee_app
from referee import poller as referee_poller

FIXTURE = Path(__file__).parent / "fixtures" / "answers_example"
KINDS = ("vulns", "chains", "objectives")


def write_state(path, seed):
    path.write_text(json.dumps({"seed": seed, "mode": "full", "mode_arg": None,
                                "started_at": f"t-{seed}", "placement": "host"}), encoding="utf-8")


@pytest.fixture
def paths(tmp_path):
    bundle = tmp_path / "answers.enc"
    seal.seal_dir([FIXTURE / k for k in KINDS], bundle)
    state = tmp_path / "state.json"
    write_state(state, "seed-a")
    return {"state": state, "bundle": bundle, "db": tmp_path / "referee.db"}


@pytest.fixture
def client(paths):
    app = referee_app.create_app(state_path=paths["state"], bundle_path=paths["bundle"],
                                 db_path=paths["db"], start_poller=False)
    return TestClient(app)


def token(seed="seed-a"):
    return {"X-Lab-Token": flags.flag_for(seed, "events-token")}


def test_healthz_always_ok(tmp_path):
    app = referee_app.create_app(state_path=tmp_path / "no", bundle_path=tmp_path / "no",
                                 db_path=tmp_path / "r.db", start_poller=False)
    assert TestClient(app).get("/healthz").status_code == 200


def test_submit_valid_flag(client):
    r = client.post("/api/submit", json={"flag": flags.flag_for("seed-a", "FLAG-EX-001")})
    assert r.status_code == 200
    assert r.json() == {"accepted": True, "ref": "EX-001", "refs": ["EX-001"]}
    prog = client.get("/api/progress").json()
    assert prog["exploited"] == ["EX-001"]
    assert prog["seed_started_at"] == "t-seed-a"


def test_submit_objective_flag(client):
    r = client.post("/api/submit", json={"flag": flags.flag_for("seed-a", "FLAG-OBJ-EX")})
    assert r.json() == {"accepted": True, "ref": "OBJ-EX", "refs": ["OBJ-EX"]}
    assert client.get("/api/progress").json()["objectives"] == ["OBJ-EX"]


def test_submit_wrong_flag(client):
    r = client.post("/api/submit", json={"flag": "LAB{000000000000000000000000}"})
    assert r.json() == {"accepted": False, "ref": None, "refs": []}
    assert client.get("/api/progress").json()["exploited"] == []


def test_stale_flag_rejected_after_reload(client, paths):
    old = flags.flag_for("seed-a", "FLAG-EX-001")
    assert client.post("/api/submit", json={"flag": old}).json()["accepted"] is True
    write_state(paths["state"], "seed-b")
    assert client.post("/api/reload").status_code == 200
    assert client.post("/api/submit", json={"flag": old}).json() == {"accepted": False, "ref": None, "refs": []}
    prog = client.get("/api/progress").json()
    assert prog["exploited"] == [] and prog["objectives"] == [] and prog["seed_started_at"] == "t-seed-b"
    new = flags.flag_for("seed-b", "FLAG-EX-001")
    assert client.post("/api/submit", json={"flag": new}).json()["accepted"] is True


def test_events_requires_token(client):
    body = {"ref": "TRIP-EX-002", "detail": {"ip": "10.0.0.1"}}
    assert client.post("/api/events", json=body).status_code == 401
    assert client.post("/api/events", json=body, headers={"X-Lab-Token": "nope"}).status_code == 401
    assert client.post("/api/events", json=body, headers=token("seed-other")).status_code == 401
    assert client.get("/api/progress").json()["exploited"] == []
    assert client.post("/api/events", json=body, headers=token()).status_code == 204
    prog = client.get("/api/progress").json()
    assert prog["exploited"] == ["EX-002"]
    assert prog["chains"] == {"C-EX-01": "partial"}


def test_progress_chain_complete_and_unplanned(client):
    client.post("/api/events", json={"ref": "EX-002", "detail": {}}, headers=token())
    client.post("/api/submit", json={"flag": flags.flag_for("seed-a", "FLAG-OBJ-EX")})
    prog = client.get("/api/progress").json()
    assert prog["unplanned"] == ["OBJ-EX"]
    client.post("/api/submit", json={"flag": flags.flag_for("seed-a", "FLAG-EX-001")})
    prog = client.get("/api/progress").json()
    assert prog["chains"] == {"C-EX-01": "complete"} and prog["unplanned"] == []


def test_missing_bundle_gives_503_with_message(paths):
    paths["bundle"].unlink()
    app = referee_app.create_app(**{"state_path": paths["state"], "bundle_path": paths["bundle"],
                                    "db_path": paths["db"], "start_poller": False})
    c = TestClient(app)
    r = c.get("/api/progress")
    assert r.status_code == 503 and "answers.enc" in r.json()["detail"]
    assert c.post("/api/submit", json={"flag": "LAB{x}"}).json()["accepted"] is False


def test_empty_bundle_gives_503(paths):
    paths["bundle"].write_bytes(b"")
    app = referee_app.create_app(state_path=paths["state"], bundle_path=paths["bundle"],
                                 db_path=paths["db"], start_poller=False)
    r = TestClient(app).get("/api/progress")
    assert r.status_code == 503 and "no answer key" in r.json()["detail"]


def test_corrupt_bundle_gives_503(paths):
    paths["bundle"].write_bytes(b"garbage")
    app = referee_app.create_app(state_path=paths["state"], bundle_path=paths["bundle"],
                                 db_path=paths["db"], start_poller=False)
    assert TestClient(app).get("/api/progress").status_code == 503


# ---- poller ----

class FakeConn:
    def __init__(self, db):
        self.db = db

    def execute(self, sql, *a):
        self.db["executed"].append(sql)
        return self

    def fetchall(self):
        rows, self.db["queue"] = self.db["queue"], []
        return rows

    def commit(self):
        pass

    def close(self):
        self.db["closed"] += 1


def make_poller(db, recorded, sql_files=None, dsns=None):
    return referee_poller.Poller(
        dsns={"staff-db": "dsn1"} if dsns is None else dsns,
        sql_files=lambda: {"staff-db": {"a.sql": "CREATE TABLE lab_audit_q(ref text);"}}
        if sql_files is None else sql_files,
        connect=lambda dsn: FakeConn(db),
        record=lambda ref, source: recorded.append((ref, source)),
        installed=set(),
    )


def test_poller_installs_once_and_records_refs():
    db = {"executed": [], "queue": [("TRIP-EX-002",), ("EX-001",)], "closed": 0}
    recorded = []
    p = make_poller(db, recorded)
    p.poll_once()
    assert recorded == [("TRIP-EX-002", "poller:staff-db"), ("EX-001", "poller:staff-db")]
    installs = [s for s in db["executed"] if s.startswith("CREATE")]
    assert len(installs) == 1
    assert any("DELETE FROM lab_audit_q RETURNING ref" in s for s in db["executed"])
    db["queue"] = [("EX-002",)]
    p.poll_once()
    assert len([s for s in db["executed"] if s.startswith("CREATE")]) == 1
    assert recorded[-1][0] == "EX-002" and db["closed"] == 2


def test_poller_errors_are_swallowed_and_retried(caplog):
    attempts = []

    def boom(dsn):
        attempts.append(dsn)
        raise OSError("down")

    p = referee_poller.Poller(dsns={"staff-db": "d"}, sql_files=lambda: {}, connect=boom,
                              record=lambda *a: None, installed=set())
    p.poll_once()
    p.poll_once()
    assert attempts == ["d", "d"]
    assert "staff-db" in caplog.text


def test_poller_idle_without_dsns():
    db = {"executed": [], "queue": [], "closed": 0}
    make_poller(db, [], dsns={}).poll_once()
    assert db["executed"] == []


def test_dsns_from_env_normalised(monkeypatch):
    monkeypatch.setenv("REFEREE_DB_STAFF_DB", "postgres://x")
    monkeypatch.setenv("UNRELATED", "1")
    assert referee_poller.dsns_from_env() == {"staff_db": "postgres://x"}


def test_tripwire_sql_from_bundle_matches_services_by_normalised_name():
    files = {"answers/tripwires/staff-db/01.sql": b"SELECT 1;", "answers/vulns/x.yaml": b"",
             "tripwires/other/readme.txt": b"x"}
    assert referee_poller.tripwire_sql(files) == {"staff_db": {"01.sql": "SELECT 1;"}}


def test_poller_feeds_app_progress(paths, monkeypatch):
    monkeypatch.setenv("REFEREE_DB_STAFF_DB", "dsn")
    db = {"executed": [], "queue": [("TRIP-EX-002",)], "closed": 0}
    monkeypatch.setattr(referee_poller, "default_connect", lambda dsn: FakeConn(db))
    app = referee_app.create_app(state_path=paths["state"], bundle_path=paths["bundle"],
                                 db_path=paths["db"], start_poller=False)
    app.state.referee.poller.poll_once()
    assert TestClient(app).get("/api/progress").json()["exploited"] == ["EX-002"]


# ---- CLI + client ----

def test_cli_submit(monkeypatch):
    seen = {}

    def fake_post(url, json=None, timeout=None, **kw):
        seen["url"], seen["json"] = url, json
        return httpx.Response(200, json={"accepted": True, "ref": "EX-001"},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(referee_client.httpx, "post", fake_post)
    result = CliRunner().invoke(main, ["submit", "LAB{abc}"])
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "accepted: EX-001"
    assert seen["url"] == "http://127.0.0.1:8099/api/submit" and seen["json"] == {"flag": "LAB{abc}"}


def test_cli_submit_lists_every_credited_id(monkeypatch):
    monkeypatch.setattr(referee_client.httpx, "post", lambda url, **kw: httpx.Response(
        200, json={"accepted": True, "ref": "EX-001", "refs": ["EX-001", "OBJ-EX"]},
        request=httpx.Request("POST", url)))
    result = CliRunner().invoke(main, ["submit", "LAB{abc}"])
    assert result.exit_code == 0 and result.output.strip() == "accepted: EX-001, OBJ-EX"


def test_cli_submit_rejected(monkeypatch):
    monkeypatch.setattr(referee_client.httpx, "post", lambda url, **kw: httpx.Response(
        200, json={"accepted": False, "ref": None, "refs": []}, request=httpx.Request("POST", url)))
    result = CliRunner().invoke(main, ["submit", "LAB{abc}"])
    assert result.exit_code == 1 and result.output.strip() == "rejected"


def test_cli_referee_option_and_port_env(monkeypatch):
    urls = []
    monkeypatch.setattr(referee_client.httpx, "post", lambda url, **kw: urls.append(url) or httpx.Response(
        200, json={"accepted": True, "ref": "X"}, request=httpx.Request("POST", url)))
    monkeypatch.setenv("LAB_REFEREE_PORT", "9000")
    CliRunner().invoke(main, ["submit", "f"])
    CliRunner().invoke(main, ["submit", "f", "--referee", "http://example.test:1/"])
    assert urls == ["http://127.0.0.1:9000/api/submit", "http://example.test:1/api/submit"]


def test_cli_progress(monkeypatch):
    data = {"seed_started_at": "t0", "exploited": ["EX-001"], "objectives": [],
            "chains": {"C-EX-01": "partial"}, "unplanned": []}
    monkeypatch.setattr(referee_client.httpx, "get", lambda url, **kw: httpx.Response(
        200, json=data, request=httpx.Request("GET", url)))
    result = CliRunner().invoke(main, ["progress"])
    assert result.exit_code == 0, result.output
    assert "EX-001" in result.output and "C-EX-01: partial" in result.output


def test_cli_progress_503_shows_message(monkeypatch):
    monkeypatch.setattr(referee_client.httpx, "get", lambda url, **kw: httpx.Response(
        503, json={"detail": "no answer key loaded"}, request=httpx.Request("GET", url)))
    result = CliRunner().invoke(main, ["progress"])
    assert result.exit_code == 2 and "no answer key loaded" in result.output


def test_cli_connection_failure(monkeypatch):
    def refuse(url, **kw):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(referee_client.httpx, "post", refuse)
    monkeypatch.setattr(referee_client.httpx, "get", refuse)
    for args in (["submit", "f"], ["progress"]):
        result = CliRunner().invoke(main, args)
        assert result.exit_code == 2
        assert "referee is not running; start the lab with `lab up`" in result.output


def test_reload_best_effort_warns_once(monkeypatch, capsys):
    def refuse(url, **kw):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(referee_client.httpx, "post", refuse)
    referee_client.reload_best_effort("http://127.0.0.1:8099")
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and err[0].startswith("warning:")


def test_reload_posts_with_short_timeout(monkeypatch):
    seen = {}
    monkeypatch.setattr(referee_client.httpx, "post", lambda url, timeout=None, **kw: seen.update(
        url=url, timeout=timeout) or httpx.Response(200, request=httpx.Request("POST", url)))
    referee_client.reload_best_effort("http://h:1")
    assert seen == {"url": "http://h:1/api/reload", "timeout": 2}


# ---- review fixes ----

def test_non_ascii_flag_is_rejected_not_500(client):
    r = client.post("/api/submit", json={"flag": "é"})
    assert r.status_code == 200 and r.json() == {"accepted": False, "ref": None, "refs": []}


def test_non_ascii_token_is_401(client):
    r = client.post("/api/events", json={"ref": "EX-002", "detail": {}}, headers={"X-Lab-Token": "é".encode("utf-8")})
    assert r.status_code == 401


def test_failing_install_does_not_block_other_files_or_drain():
    db = {"executed": [], "queue": [("TRIP-EX-002",)], "closed": 0}

    class Conn(FakeConn):
        def execute(self, sql, *a):
            if "BAD" in sql:
                raise RuntimeError("syntax")
            return super().execute(sql, *a)

    recorded = []
    p = referee_poller.Poller(
        dsns={"s": "d"}, sql_files=lambda: {"s": {"a.sql": "BAD", "b.sql": "CREATE OK;"}},
        connect=lambda dsn: Conn(db), record=lambda r, s: recorded.append(r), installed=set())
    p.poll_once()
    assert "CREATE OK;" in db["executed"] and recorded == ["TRIP-EX-002"]


def test_reload_does_not_reinstall_unchanged_tripwires(paths, monkeypatch):
    monkeypatch.setenv("REFEREE_DB_S", "dsn")
    db = {"executed": [], "queue": [], "closed": 0}
    monkeypatch.setattr(referee_poller, "default_connect", lambda dsn: FakeConn(db))
    app = referee_app.create_app(state_path=paths["state"], bundle_path=paths["bundle"],
                                 db_path=paths["db"], start_poller=False)
    r = app.state.referee
    r.tripwires = {"s": {"a.sql": "CREATE T;"}}
    r.poller.poll_once()
    TestClient(app).post("/api/reload")
    r.tripwires = {"s": {"a.sql": "CREATE T;"}}
    r.poller.poll_once()
    assert db["executed"].count("CREATE T;") == 1


def test_seed_change_detected_without_reload(client, paths):
    old = flags.flag_for("seed-a", "FLAG-EX-001")
    assert client.post("/api/submit", json={"flag": old}).json()["accepted"] is True
    write_state(paths["state"], "seed-b")
    assert client.get("/api/progress").json()["exploited"] == []
    assert client.post("/api/submit", json={"flag": old}).json()["accepted"] is False
    assert client.post("/api/submit", json={"flag": flags.flag_for("seed-b", "FLAG-EX-001")}).json()["accepted"] is True


# ---- one flag, several ids ----

@pytest.fixture
def shared_client(tmp_path):
    """A key where the objective's proof is the same flag as EX-001's (one flag proves both)."""
    import shutil
    src = tmp_path / "key"
    for k in KINDS:
        shutil.copytree(FIXTURE / k, src / k)
    obj = src / "objectives" / "OBJ-EX.yaml"
    obj.write_text(obj.read_text(encoding="utf-8").replace("FLAG-OBJ-EX", "FLAG-EX-001"), encoding="utf-8")
    bundle = tmp_path / "answers.enc"
    seal.seal_dir([src / k for k in KINDS], bundle)
    state = tmp_path / "state.json"
    write_state(state, "seed-a")
    app = referee_app.create_app(state_path=state, bundle_path=bundle, db_path=tmp_path / "r.db", start_poller=False)
    return TestClient(app)


def test_shared_flag_credits_the_vuln_and_the_objective(shared_client):
    r = shared_client.post("/api/submit", json={"flag": flags.flag_for("seed-a", "FLAG-EX-001")}).json()
    assert r == {"accepted": True, "ref": "EX-001", "refs": ["EX-001", "OBJ-EX"]}
    prog = shared_client.get("/api/progress").json()
    assert prog["exploited"] == ["EX-001"] and prog["objectives"] == ["OBJ-EX"]
    assert prog["chains"] == {"C-EX-01": "complete"} and prog["unplanned"] == []


def test_shared_flag_resubmitted_keeps_both(shared_client):
    flag = flags.flag_for("seed-a", "FLAG-EX-001")
    for _ in range(2):
        assert shared_client.post("/api/submit", json={"flag": flag}).json()["refs"] == ["EX-001", "OBJ-EX"]
    prog = shared_client.get("/api/progress").json()
    assert prog["exploited"] == ["EX-001"] and prog["objectives"] == ["OBJ-EX"]


def test_match_flag_returns_every_id_in_order(shared_client):
    ref = shared_client.app.state.referee
    assert ref.match_flag(flags.flag_for("seed-a", "FLAG-EX-001")) == ["EX-001", "OBJ-EX"]
    assert ref.match_flag("LAB{000000000000000000000000}") == []
