"""Simulated people's passwords are per-seed values, never literals in tracked files."""
import hashlib
import re
import subprocess
from pathlib import Path

from lab import lifecycle

ROOT = Path(__file__).resolve().parents[2]

# sha256 of the retired persona passwords (the values themselves must not reappear in tracked files).
RETIRED = {
    "23080739879b989f5c8a00bf061e496f1d4ea1bf9274ebd88b984b3d864c8690",
    "9f9653ecdfbc93732d7655209cb2573cea0a85360be9450041717af6d9715a03",
    "8dd8861a97f937aa4c8941f89f7c2c6bf1e66cb7b76ce66cb9d8a3cacb39ac26",
}
# The shape those passwords had; nothing in the tree should look like one.
SHAPE = re.compile(r"\b[A-Z][a-z]-\d{4}-[A-Z][a-z]+-[A-Z][a-z]+\b")
TOKEN = re.compile(r"[A-Za-z0-9._@!#%+=-]{8,40}")


def _tracked_text():
    names = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    for name in names.decode().split("\0"):
        path = ROOT / name
        if not name or not path.is_file() or path.suffix in (".enc", ".png", ".ico", ".pb"):
            continue
        try:
            yield name, path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue


def test_no_persona_password_literal_in_tracked_files():
    hits = []
    for name, text in _tracked_text():
        hits += [(name, m.group(0)) for m in SHAPE.finditer(text)]
        for tok in TOKEN.findall(text):
            if hashlib.sha256(tok.encode()).hexdigest() in RETIRED:
                hits.append((name, "<retired persona password>"))
    assert hits == []


def test_retired_hashes_still_detect_their_shape():
    # Positive control for the scan: a made-up value of the old shape is found.
    assert SHAPE.search("x = '" + "-".join(["Zz", "1234", "Alpha", "Beta"]) + "'")


def test_persona_password_matches_the_documented_derivation():
    assert lifecycle.persona_password("owner", "s33d") == hashlib.sha256(b"persona-owner:s33d").hexdigest()[:24]
    env = lifecycle.persona_env("s33d", ["staff", "owner"])
    assert env == {"NS_PERSONA_STAFF_PASSWORD": lifecycle.persona_password("staff", "s33d"),
                   "NS_PERSONA_OWNER_PASSWORD": lifecycle.persona_password("owner", "s33d")}
    assert env["NS_PERSONA_STAFF_PASSWORD"] != env["NS_PERSONA_OWNER_PASSWORD"]
    assert lifecycle.persona_password("owner", "other") != lifecycle.persona_password("owner", "s33d")
