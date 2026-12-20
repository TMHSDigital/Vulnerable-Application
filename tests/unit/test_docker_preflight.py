import subprocess

from click.testing import CliRunner

from lab import docker
from lab.cli import main


def _run_status():
    result = CliRunner().invoke(main, ["status"])
    lines = [ln for ln in result.output.splitlines() if ln.strip()]
    return result, lines


def _fake_run(info_rc=0, compose_rc=0):
    def fake(cmd, **kwargs):
        rc = info_rc if cmd[1:] == ["info"] else compose_rc
        return subprocess.CompletedProcess(cmd, rc, "", "")
    return fake


def test_preflight_no_docker(monkeypatch):
    monkeypatch.setattr(docker.shutil, "which", lambda name: None)
    result, lines = _run_status()
    assert result.exit_code == 2
    assert len(lines) == 1 and "Docker was not found" in lines[0]
    assert "Traceback" not in result.output


def test_preflight_daemon_down(monkeypatch):
    monkeypatch.setattr(docker.shutil, "which", lambda name: "docker")
    monkeypatch.setattr(docker.subprocess, "run", _fake_run(info_rc=1))
    result, lines = _run_status()
    assert result.exit_code == 2
    assert len(lines) == 1 and "Docker is installed but not running" in lines[0]


def test_preflight_compose_v1(monkeypatch):
    monkeypatch.setattr(docker.shutil, "which", lambda name: "docker")
    monkeypatch.setattr(docker.subprocess, "run", _fake_run(compose_rc=1))
    result, lines = _run_status()
    assert result.exit_code == 2
    assert len(lines) == 1 and "Docker Compose v2 is required" in lines[0]


def test_preflight_ok(monkeypatch):
    monkeypatch.setattr(docker.shutil, "which", lambda name: "docker")
    monkeypatch.setattr(docker.subprocess, "run", _fake_run())
    docker.preflight()
