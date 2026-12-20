import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SH = shutil.which("sh")
pytestmark = pytest.mark.skipif(SH is None, reason="sh not available")

FOOTER = "Training environment by TMHSDigital/Vulnerable-Application. Intentionally vulnerable. Never expose to a network."


def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "t@example.test")
    _git(tmp_path, "config", "user.name", "t")
    return tmp_path


def _write(repo, rel, text):
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    _git(repo, "add", "-f", rel)


def _run(repo, *args):
    env = dict(os.environ, PYTHON=sys.executable, PYTHONPATH=str(REPO))
    return subprocess.run(
        [SH, str(REPO / "scripts" / "pre-commit"), *args],
        cwd=repo, env=env, capture_output=True, text=True,
    )


def test_precommit_blocks_plaintext(repo):
    _write(repo, "answers/vulns/x.yaml", "id: x\n")
    r = _run(repo)
    assert r.returncode == 1
    assert "answers/vulns/x.yaml" in r.stdout + r.stderr


def test_precommit_blocks_walkthroughs_and_private(repo):
    _write(repo, "walkthroughs/a.md", "x\n")
    _write(repo, ".private/n.md", "x\n")
    out = _run(repo)
    text = out.stdout + out.stderr
    assert out.returncode == 1 and "walkthroughs/a.md" in text and ".private/n.md" in text


def test_precommit_allows_fixtures_and_sealed(repo):
    _write(repo, "tests/unit/fixtures/answers_example/vulns/EX-001.yaml", "id: EX-001\n")
    _write(repo, "answers.enc", "ZZZ\n")
    assert _run(repo).returncode == 0


def test_precommit_blocks_spoiler_words(repo):
    _write(repo, "services/shop/a.js", "// sqli\n")
    r = _run(repo)
    assert r.returncode == 1 and "services/shop/a.js" in r.stdout + r.stderr


@pytest.mark.parametrize("word", ["vuln", "exploit", "XSS", "ssrf", "rce", "ctf", "backdoor",
                                  "flag{abc}", "LAB{abc}", "NG-001", "intentionally insecure"])
def test_precommit_each_word_blocked(repo, word):
    _write(repo, "seed/data.sql", f"-- note {word} here\n")
    assert _run(repo).returncode == 1


@pytest.mark.parametrize("text", [
    "def vuln_login(): pass",          # underscore
    "is_vuln = True",
    "sqli_endpoint = 1",
    "rce_handler()",
    "xss_filter()",
    "vulns = []",                      # plural
    "backdoors = []",
    "vulnerable = 1",                  # stems
    "vulnerability()",
    "exploitation()",
    "exploits()",
    "sqliLogin()",                     # camelCase prefix
    "xssFilter()",
    "const ctfMode = 1",
])
def test_precommit_forms_blocked(repo, text):
    _write(repo, "services/shop/a.js", text + "\n")
    assert _run(repo).returncode == 1


@pytest.mark.parametrize("text", ["source", "force", "resource", "exploration", "circe",
                                  "success", "payload", "reinforce", "SOURCE", "FORCE"])
def test_precommit_negative_words(repo, text):
    _write(repo, "services/shop/ok.js", f"const {text} = 1;\n")
    assert _run(repo).returncode == 0


def test_precommit_footer_allowed(repo):
    _write(repo, "compose/footer.html", f"<footer>{FOOTER}</footer>\n")
    assert _run(repo).returncode == 0


def test_precommit_footer_allowlist_is_load_bearing():
    from lab import precommit
    assert precommit.SPOILER_RE.search(FOOTER)  # raw footer trips the regex
    assert precommit.scan_text(FOOTER) == []  # ...so only the allow-list exempts it
    assert precommit.scan_text(FOOTER + " vulnerable") != []  # exemption is exact, not line-wide


def test_precommit_ignores_other_dirs(repo):
    _write(repo, "docs/notes.md", "talks about exploit and sqli\n")
    assert _run(repo).returncode == 0


def test_precommit_all_scans_tracked_files(repo):
    _write(repo, "services/shop/a.js", "// backdoor\n")
    _git(repo, "commit", "-q", "-m", "x")
    assert _run(repo).returncode == 0  # nothing staged
    r = _run(repo, "--all")
    assert r.returncode == 1 and "services/shop/a.js" in r.stdout + r.stderr
