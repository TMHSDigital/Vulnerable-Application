"""The user-facing docs: the README's warning and command coverage, and no catalogue ids in tracked markdown."""
import re
import subprocess

import pytest

from lab.cli import main
from lab.paths import repo_root

FOOTER = ("Training environment by TMHSDigital/Vulnerable-Application. Intentionally vulnerable. "
          "Never expose to a network.")
WARNING = "Run only on your own machine or CI runner. Never deploy to a public or shared network."
CATALOGUE_ID = re.compile(r"NG-\d{3}|C-NG-|OBJ-NG-|D-NG-")
USER_DOCS = ("README.md", "SECURITY.md", "docs/player-guide.md", "docs/tool-testing.md")


def _readme() -> str:
    return (repo_root() / "README.md").read_text(encoding="utf-8")


def _flat(text: str) -> str:
    """Collapse whitespace and blockquote markers, so wrapped lines still match."""
    return " ".join(text.replace("\n>", "\n").split())


def test_readme_carries_the_warning_at_the_top():
    top = _flat(_readme().split("\n## ", 1)[0])
    assert FOOTER in top
    assert WARNING in top


@pytest.mark.parametrize("command", sorted(main.commands))
def test_readme_names_every_cli_command(command):
    assert f"lab {command}" in _readme(), f"README does not mention `lab {command}`"


@pytest.mark.parametrize("path", USER_DOCS)
def test_user_docs_exist(path):
    assert (repo_root() / path).is_file()


def _tracked_markdown() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", "--", "*.md"], cwd=repo_root(), capture_output=True,
                         check=True).stdout.decode("utf-8")
    return [p for p in out.split("\0") if p and not p.startswith("docs/superpowers/")]


def test_no_catalogue_ids_in_tracked_markdown():
    files = set(_tracked_markdown()) | {p for p in USER_DOCS if (repo_root() / p).is_file()}
    assert "README.md" in files
    hits = []
    for rel in sorted(files):
        text = (repo_root() / rel).read_text(encoding="utf-8")
        hits += [f"{rel}: {m.group(0)}" for m in CATALOGUE_ID.finditer(text)]
    assert not hits, hits
