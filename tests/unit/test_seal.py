import gzip
import io
import shutil
import tarfile
from pathlib import Path

import pytest
from click.testing import CliRunner
from cryptography.fernet import Fernet

from lab import seal
from lab.answers import load_answer_dir
from lab.cli import main
from lab.errors import LabError

FIXTURE = Path(__file__).parent / "fixtures" / "answers_example"
WALK = Path(__file__).parent / "fixtures" / "walkthroughs_example"
KINDS = ("vulns", "chains", "objectives")


def _srcs():
    return [FIXTURE / k for k in KINDS]


def _make_root(tmp_path, walkthroughs=True):
    root = tmp_path / "root"
    shutil.copytree(FIXTURE, root / "answers")
    if walkthroughs:
        shutil.copytree(WALK, root / "walkthroughs")
    return root


@pytest.fixture
def root(tmp_path, monkeypatch):
    r = _make_root(tmp_path)
    monkeypatch.setattr(seal, "repo_root", lambda: r)
    return r


def test_roundtrip(tmp_path):
    out = tmp_path / "answers.enc"
    seal.seal_dir(_srcs(), out)
    assert seal.load_sealed_answers(out) == load_answer_dir(FIXTURE)


def test_seal_deterministic_plaintext(tmp_path):
    a, b = tmp_path / "a.enc", tmp_path / "b.enc"
    seal.seal_dir(_srcs(), a)
    seal.seal_dir(_srcs(), b)
    f = Fernet(seal.PUBLISHED_KEY)
    assert a.read_bytes() != b.read_bytes()  # Fernet IV differs
    assert f.decrypt(a.read_bytes()) == f.decrypt(b.read_bytes())
    tar = tarfile.open(fileobj=io.BytesIO(gzip.decompress(f.decrypt(a.read_bytes()))))
    members = tar.getmembers()
    assert [m.name for m in members] == sorted(m.name for m in members)
    assert all(m.mtime == 0 and m.uid == 0 and m.gid == 0 for m in members)


def test_missing_bundle(tmp_path):
    with pytest.raises(LabError, match="answers.enc not found"):
        seal.load_sealed_answers(tmp_path / "answers.enc")


def test_tampered_bundle(tmp_path):
    out = tmp_path / "answers.enc"
    seal.seal_dir(_srcs(), out)
    data = bytearray(out.read_bytes())
    data[len(data) // 2] ^= 0x01
    out.write_bytes(bytes(data))
    with pytest.raises(LabError, match="answers.enc is corrupted or was sealed with a different key"):
        seal.load_sealed_answers(out)


def test_empty_key_rejected(tmp_path):
    empty = tmp_path / "empty"
    (empty / "vulns").mkdir(parents=True)
    out = tmp_path / "answers.enc"
    seal.seal_dir([empty / "vulns"], out)
    with pytest.raises(LabError, match="empty"):
        seal.load_sealed_answers(out)


def test_validate_rejects_empty(tmp_path):
    d = tmp_path / "ans"
    (d / "vulns").mkdir(parents=True)
    r = CliRunner().invoke(main, ["validate", str(d)])
    assert r.exit_code == 2 and "empty" in r.output


def test_unrecognised_directory_rejected(tmp_path):
    d = tmp_path / "ans"
    shutil.copytree(FIXTURE, d)
    (d / "vuln").mkdir()
    (d / "vuln" / "x.yaml").write_text("id: x\n")
    r = CliRunner().invoke(main, ["validate", str(d)])
    assert r.exit_code == 2 and "unrecognised directory" in r.output
    out = tmp_path / "answers.enc"
    seal.seal_dir(_srcs() + [d / "vuln"], out)
    with pytest.raises(LabError, match="unrecognised directory"):
        seal.load_sealed_answers(out)


def test_hints_levels(root):
    runner = CliRunner()
    assert runner.invoke(main, ["seal"]).exit_code == 0
    r = runner.invoke(main, ["hints", "EX-001"])
    assert r.exit_code == 0 and "generic hint one" in r.output
    assert "hint two" not in r.output
    r = runner.invoke(main, ["hints", "EX-001", "--level", "3"])
    assert all(s in r.output for s in ("hint one", "hint two", "hint three"))
    r = runner.invoke(main, ["hints", "EX-999"])
    assert r.exit_code == 2 and "unknown id EX-999" in r.output


def test_seal_unlock_cycle(root):
    runner = CliRunner()
    r = runner.invoke(main, ["seal"])
    assert r.exit_code == 0, r.output
    assert (root / "answers.enc").is_file() and (root / "walkthroughs.enc").is_file()
    original = (root / "answers" / "vulns" / "EX-001.yaml").read_bytes()
    shutil.rmtree(root / "answers")
    shutil.rmtree(root / "walkthroughs")
    r = runner.invoke(main, ["unlock"])
    assert r.exit_code == 0, r.output
    assert (root / "answers" / "vulns" / "EX-001.yaml").read_bytes() == original
    md = (root / "walkthroughs" / "EX-001.md").read_text(encoding="utf-8")
    assert md.startswith(seal.BENCHMARK_CANARY)


def test_seal_is_idempotent_on_canary(root):
    runner = CliRunner()
    runner.invoke(main, ["seal"])
    shutil.rmtree(root / "walkthroughs")
    runner.invoke(main, ["unlock"])
    runner.invoke(main, ["seal"])
    shutil.rmtree(root / "walkthroughs")
    runner.invoke(main, ["unlock"])
    md = (root / "walkthroughs" / "EX-001.md").read_text(encoding="utf-8")
    assert md.count(seal.BENCHMARK_CANARY) == 1


def test_unlock_refuses_overwrite_unless_force(root):
    runner = CliRunner()
    runner.invoke(main, ["seal"])
    target = root / "answers" / "vulns" / "EX-001.yaml"
    target.write_text("changed\n")
    r = runner.invoke(main, ["unlock"])
    assert r.exit_code == 2 and "--force" in r.output and target.read_text() == "changed\n"
    r = runner.invoke(main, ["unlock", "--force"])
    assert r.exit_code == 0 and target.read_text() != "changed\n"


def test_seal_without_walkthroughs(tmp_path, monkeypatch):
    r = _make_root(tmp_path, walkthroughs=False)
    monkeypatch.setattr(seal, "repo_root", lambda: r)
    res = CliRunner().invoke(main, ["seal"])
    assert res.exit_code == 0 and "walkthroughs" in res.output
    assert (r / "answers.enc").is_file() and not (r / "walkthroughs.enc").exists()


def test_open_bundle_rejects_path_traversal(tmp_path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        info = tarfile.TarInfo("../evil.txt")
        info.size = 1
        t.addfile(info, io.BytesIO(b"x"))
    out = tmp_path / "answers.enc"
    out.write_bytes(Fernet(seal.PUBLISHED_KEY).encrypt(gzip.compress(buf.getvalue())))
    with pytest.raises(LabError, match="unsafe path"):
        seal.open_bundle(out)


def _craft(path, names):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        for n in names:
            info = tarfile.TarInfo(n)
            info.size = 1
            t.addfile(info, io.BytesIO(b"x"))
    path.write_bytes(Fernet(seal.PUBLISHED_KEY).encrypt(gzip.compress(buf.getvalue())))


@pytest.mark.parametrize("bad", ["conftest.py", ".git/hooks/pre-commit", "scripts/pre-commit",
                                 "answers/schema/vuln.schema.json", "walkthroughs/a.md"])
def test_unlock_refuses_members_outside_allowed_dirs(tmp_path, monkeypatch, bad):
    r = tmp_path / "root"
    r.mkdir()
    monkeypatch.setattr(seal, "repo_root", lambda: r)
    _craft(r / "answers.enc", ["answers/vulns/ok.yaml", bad])
    res = CliRunner().invoke(main, ["unlock"])
    assert res.exit_code == 2 and "outside" in res.output
    assert not any(p.is_file() and p.suffix != ".enc" for p in r.rglob("*"))


def test_unlock_refuses_bad_walkthrough_bundle_before_writing(tmp_path, monkeypatch):
    r = tmp_path / "root"
    r.mkdir()
    monkeypatch.setattr(seal, "repo_root", lambda: r)
    _craft(r / "answers.enc", ["answers/vulns/ok.yaml"])
    _craft(r / "walkthroughs.enc", ["walkthroughs/a.md", "conftest.py"])
    res = CliRunner().invoke(main, ["unlock"])
    assert res.exit_code == 2 and "outside" in res.output
    assert not (r / "answers").exists() and not (r / "conftest.py").exists()


# --- generated artifacts are never sealed, and never block an unlock (R38) ---

def _add_exploits(root):
    ex = root / "answers" / "exploits"
    ex.mkdir(parents=True, exist_ok=True)
    (ex / "test_demo.py").write_text("def test_demo():\n    assert 1 + 1 == 2\n", encoding="utf-8")
    return ex


def _run_pytest(directory):
    import subprocess
    import sys
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:randomly", str(directory)],
                          cwd=directory, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert any((directory / "__pycache__").glob("*.pyc"))


@pytest.mark.parametrize("name,generated", [
    ("answers/exploits/__pycache__/conftest.cpython-313-pytest-9.1.1.pyc", True),
    ("answers/exploits/.pytest_cache/v/cache/nodeids", True),
    ("answers/exploits/helper.pyc", True),
    ("answers/exploits/node_modules/x/index.js", True),
    ("answers/exploits/run.score.json", True),
    ("answers/exploits/conftest.py", False),
    ("answers/vulns/NG-001.yaml", False),
    ("walkthroughs/pycache-notes.md", False),
])
def test_is_generated(name, generated):
    assert seal.is_generated(name) is generated


def test_sealed_bundle_contains_no_generated_files(root):
    ex = _add_exploits(root)
    _run_pytest(ex)
    (ex / ".pytest_cache").mkdir(exist_ok=True)
    (ex / ".pytest_cache" / "README.md").write_text("cache\n", encoding="utf-8")
    (ex / "stray.pyc").write_bytes(b"\0junk")
    assert CliRunner().invoke(main, ["seal"]).exit_code == 0
    names = list(seal.open_bundle(root / "answers.enc"))
    assert "answers/exploits/test_demo.py" in names
    assert [n for n in names if seal.is_generated(n)] == []


def test_unlock_succeeds_after_a_pytest_run(root):
    runner = CliRunner()
    ex = _add_exploits(root)
    assert runner.invoke(main, ["seal"]).exit_code == 0
    shutil.rmtree(root / "walkthroughs")  # sealed with the canary, so the plaintext differs by design
    _run_pytest(ex)  # creates answers/exploits/__pycache__
    r = runner.invoke(main, ["unlock"])
    assert r.exit_code == 0, r.output


def test_unlock_ignores_byte_code_in_an_older_bundle(root, monkeypatch):
    runner = CliRunner()
    ex = _add_exploits(root)
    cache = ex / "__pycache__"
    cache.mkdir()
    (cache / "test_demo.cpython-313-pytest-9.1.1.pyc").write_bytes(b"sealed byte-code")
    monkeypatch.setattr(seal, "is_generated", lambda name: False)  # seal the way older versions did
    assert runner.invoke(main, ["seal"]).exit_code == 0
    monkeypatch.undo()
    monkeypatch.setattr(seal, "repo_root", lambda: root)
    assert any("__pycache__" in n for n in seal.open_bundle(root / "answers.enc"))
    (cache / "test_demo.cpython-313-pytest-9.1.1.pyc").write_bytes(b"local byte-code")  # a later pytest run
    shutil.rmtree(root / "walkthroughs")
    r = runner.invoke(main, ["unlock"])
    assert r.exit_code == 0, r.output
    assert (cache / "test_demo.cpython-313-pytest-9.1.1.pyc").read_bytes() == b"local byte-code"


def test_repository_bundle_has_no_generated_files():
    names = list(seal.open_bundle(seal.repo_root() / "answers.enc"))
    assert names and [n for n in names if seal.is_generated(n)] == []
