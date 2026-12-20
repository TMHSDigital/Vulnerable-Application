"""Commit guard: keep plaintext answer material and spoiler words out of git.

Usage: python -m lab.precommit [--all]
Scans staged files (index content), or every tracked file with --all.
"""
from __future__ import annotations

import re
import subprocess
import sys

FOOTER = (
    "Training environment by TMHSDigital/Vulnerable-Application. "
    "Intentionally vulnerable. Never expose to a network."
)

# Repo-relative prefixes whose contents must only ever be committed sealed.
FORBIDDEN_PREFIXES = (
    "answers/vulns/", "answers/chains/", "answers/objectives/",
    "answers/exploits/", "answers/tripwires/", "walkthroughs/", ".private/",
)
# Directories whose files must not use spoiler vocabulary.
SCANNED_PREFIXES = ("services/", "seed/", "compose/")

# Left boundary: not preceded by a letter/digit (so `_` and punctuation separate words).
# Right boundary: not followed by a lowercase letter/digit (so `sqliLogin` still matches
# but `sources` / `forced` do not). Stems consume the rest of the word.
_LEFT = r"(?<![A-Za-z0-9])"
_RIGHT = r"(?![a-z0-9])"
_WORDS = (
    r"vulns?|vulnerab\w*|exploit\w*|sqli|xss|ssrf|rce|ctf|backdoors?|intentionally insecure"
)
_PREFIXED = r"flag\{|LAB\{|NG-0"  # boundary on the word side only
SPOILER_RE = re.compile(
    _LEFT + r"(?i:(?:" + _WORDS + r"))" + _RIGHT + "|" + _LEFT + r"(?i:(?:" + _PREFIXED + r"))"
)


def _git(*args: str) -> bytes:
    proc = subprocess.run(["git", *args], capture_output=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr.decode("utf-8", "replace"))
        raise SystemExit(2)
    return proc.stdout


def _paths(scan_all: bool) -> list[str]:
    if scan_all:
        out = _git("ls-files", "-z")
    else:
        out = _git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
    return [p for p in out.decode("utf-8").split("\0") if p]


def scan_text(text: str) -> list[tuple[int, str]]:
    """Return (line number, matched word) for spoiler words, ignoring the footer."""
    hits = []
    for n, line in enumerate(text.replace(FOOTER, "").splitlines(), start=1):
        for m in SPOILER_RE.finditer(line):
            hits.append((n, m.group(0)))
    return hits


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    scan_all = "--all" in args
    problems: list[str] = []
    for path in _paths(scan_all):
        if path.startswith(FORBIDDEN_PREFIXES):
            problems.append(f"{path}: plaintext answer material must not be committed (use `lab seal`)")
            continue
        if path.startswith(SCANNED_PREFIXES):
            try:
                text = _git("show", f":{path}").decode("utf-8")
            except UnicodeDecodeError:
                continue
            for line, word in scan_text(text):
                problems.append(f"{path}:{line}: spoiler word '{word}'")
    if problems:
        sys.stderr.write("commit guard blocked this commit:\n")
        for p in problems:
            sys.stderr.write(f"  {p}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
