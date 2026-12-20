import io
import subprocess

import pytest

from lab import docker
from lab.errors import LabError


class FakePopen:
    def __init__(self, rc=0, stderr="", stdout="", raises=None):
        if raises:
            raise raises
        self.returncode = rc
        self.stderr = io.StringIO(stderr)
        self.stdout = io.StringIO(stdout)

    def wait(self):
        return self.returncode


def _patch(monkeypatch, **kw):
    monkeypatch.setattr(docker.subprocess, "Popen", lambda cmd, **k: FakePopen(**kw))


def test_compose_failure_becomes_laberror(monkeypatch, capsys):
    stderr = "\n".join(f"line {i}" for i in range(40)) + "\nboom\n"
    _patch(monkeypatch, rc=1, stderr=stderr)
    with pytest.raises(LabError) as exc:
        docker.compose(["--project-name", "x", "up", "-d"])
    msg = exc.value.message
    assert "compose up" in msg and "boom" in msg and "line 39" in msg
    assert "line 0" not in msg
    assert "line 0" in capsys.readouterr().err  # full stream still reached the terminal


def test_stderr_streams_on_success(monkeypatch, capsys):
    _patch(monkeypatch, rc=0, stderr="building step 1\nbuilding step 2\n")
    docker.compose(["up"])
    assert "building step 1\nbuilding step 2\n" in capsys.readouterr().err


def test_capture_returns_stdout(monkeypatch):
    _patch(monkeypatch, stdout="hello\n")
    assert docker.run_docker(["stats"], capture=True).stdout == "hello\n"


def test_compose_missing_docker(monkeypatch):
    _patch(monkeypatch, raises=FileNotFoundError("docker"))
    with pytest.raises(LabError, match="Docker was not found"):
        docker.compose(["ps"])


def test_compose_check_false_returns(monkeypatch):
    _patch(monkeypatch, rc=1, stderr="x\n")
    assert docker.compose(["ps"], check=False).returncode == 1
