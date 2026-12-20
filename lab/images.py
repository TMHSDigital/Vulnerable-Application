"""Source digests of the lab images.

Every published image carries the label `vulnlab.source-digest`: a digest of the files its Dockerfile copies
from the build context (the whole context for `COPY . .`, minus .dockerignore), the Dockerfile itself and
answers.enc. The release workflow labels the images with it (`python -m lab.images`), and `lab up` compares
the label of a pulled or cached image with the checkout's digest before using it.

The digest is the same on every OS: paths are relative POSIX paths in sorted order, and text files have
CRLF normalised to LF, as .gitattributes (`* text=auto eol=lf`, `*.enc`/`*.png` binary) does on checkout.

Usage: python -m lab.images   print LAB_DIGEST_<SERVICE>=<digest> lines (for $GITHUB_ENV)
"""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path, PurePosixPath

import yaml

from lab.errors import LabError
from lab.paths import repo_root

LABEL = "vulnlab.source-digest"
REGISTRY = "ghcr.io/tmhsdigital/vulnlab-"
FORMAT = "vulnlab-source-digest-v1"
COMPOSE_FILES = ("compose/base.yml", "compose/northgate.yml")
BINARY_SUFFIXES = {".enc", ".png"}
ANSWERS = "answers.enc"


def image_name(service: str, version: str) -> str:
    """Published image of a service (compose/images.yml names the same)."""
    return f"{REGISTRY}{service}:{version}"


def env_name(service: str) -> str:
    """Compose variable carrying a service's digest (compose/images.yml labels read it)."""
    return "LAB_DIGEST_" + re.sub(r"[^A-Za-z0-9]", "_", service).upper()


def built_services(root: Path | None = None) -> dict[str, tuple[Path, Path]]:
    """{service: (build context dir, Dockerfile)} for every service with a `build:`."""
    root = root or repo_root()
    out: dict[str, tuple[Path, Path]] = {}
    for name in COMPOSE_FILES:
        path = root / name
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for svc, spec in (data.get("services") or {}).items():
            build = (spec or {}).get("build")
            if not build:
                continue
            if isinstance(build, str):
                build = {"context": build}
            context = (path.parent / build.get("context", ".")).resolve()
            dockerfile = (context / build.get("dockerfile", "Dockerfile")).resolve()
            out[svc] = (context, dockerfile)
    return out


def _normalise(path: Path) -> bytes:
    data = path.read_bytes()
    if path.suffix.lower() in BINARY_SUFFIXES or b"\0" in data:
        return data
    return data.replace(b"\r\n", b"\n")


def _glob_regex(pattern: str) -> re.Pattern:
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pattern[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out + r"\Z")


def _ignore_rules(context: Path) -> list[tuple[bool, re.Pattern]]:
    path = context / ".dockerignore"
    if not path.is_file():
        return []
    rules = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        negate = line.startswith("!")
        pat = line[1:] if negate else line
        pat = str(PurePosixPath(pat.strip("/")))
        rules.append((negate, _glob_regex(pat)))
    return rules


def _ignored(rel: str, rules: list[tuple[bool, re.Pattern]]) -> bool:
    """Docker semantics: the last matching rule wins; a rule matching a parent directory covers its files."""
    parts = rel.split("/")
    candidates = ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]
    ignored = False
    for negate, rx in rules:
        if any(rx.match(c) for c in candidates):
            ignored = not negate
    return ignored


class DockerfileError(LabError):
    """A Dockerfile uses a form the source digest cannot account for."""


_COPY_FLAGS = ("--chown=", "--chmod=", "--link")
_SAFE_SOURCE = re.compile(r"[A-Za-z0-9._/*?\[\]-]+")


def _logical_lines(dockerfile: Path):
    """(first line number, instruction text, continued?) with backslash continuations joined."""
    lines = dockerfile.read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines):
        start, text, continued = i + 1, lines[i].strip(), False
        if re.match(r"#\s*(escape|syntax)\s*=", text, re.I):
            raise DockerfileError(f"{dockerfile}:{start}: parser directive {text!r} is not supported")
        while text.endswith("\\") and i + 1 < len(lines):
            i += 1
            nxt = lines[i].strip()
            if nxt.startswith("#"):
                continue
            text, continued = text[:-1].rstrip() + " " + nxt, True
        i += 1
        if text and not text.startswith("#"):
            yield start, text, continued


def _copy_sources(dockerfile: Path) -> list[str]:
    """Context-relative sources of every COPY that reads the build context.

    Only the plain shell form is understood: `COPY [--chown=..|--chmod=..|--link] <src>... <dest>` on one
    line, plus `COPY --from=<stage> ...` (reads another stage, not the context). Anything else that could
    read the context (ADD, JSON form, continuation lines, heredocs, variables, other flags, ONBUILD,
    RUN --mount=type=bind) raises DockerfileError instead of being skipped.
    """
    sources: list[str] = []
    for line_no, text, continued in _logical_lines(dockerfile):
        where = f"{dockerfile}:{line_no}"
        word, _, rest = text.partition(" ")
        word = word.upper()
        if word == "ONBUILD":
            raise DockerfileError(f"{where}: ONBUILD is not supported by the source digest")
        if word == "RUN" and re.search(r"--mount=[^ ]*type=bind", rest) and "from=" not in rest:
            raise DockerfileError(f"{where}: RUN --mount=type=bind reads the build context; not supported")
        if word == "ADD":
            raise DockerfileError(f"{where}: ADD is not supported by the source digest; use COPY")
        if word != "COPY":
            continue
        if continued:
            raise DockerfileError(f"{where}: COPY split over several lines is not supported")
        rest = rest.strip()
        if rest.startswith("["):
            raise DockerfileError(f"{where}: JSON-form COPY is not supported")
        if "<<" in rest:
            raise DockerfileError(f"{where}: heredoc COPY is not supported")
        tokens = rest.split()
        flags = [t for t in tokens if t.startswith("--")]
        args = [t for t in tokens if not t.startswith("--")]
        if any(f.startswith("--from=") for f in flags):
            continue  # copies from another stage, not from the build context
        for flag in flags:
            if not flag.startswith(_COPY_FLAGS):
                raise DockerfileError(f"{where}: COPY flag {flag} is not supported")
        if len(args) < 2:
            raise DockerfileError(f"{where}: COPY needs at least one source and a destination")
        for src in args[:-1]:
            if not _SAFE_SOURCE.fullmatch(src) or ".." in src.split("/"):
                raise DockerfileError(f"{where}: COPY source {src!r} is not supported")
        sources.extend(args[:-1])
    return sources


def _context_files(context: Path, sources: list[str]) -> set[str]:
    rules = _ignore_rules(context)
    found: set[Path] = set()
    for src in sources:
        src = str(PurePosixPath(src.strip("/") or "."))
        matches = list(context.glob(src)) if any(ch in src for ch in "*?[") else [context / src]
        for m in matches:
            if m.is_file():
                found.add(m)
            elif m.is_dir():
                found.update(p for p in m.rglob("*") if p.is_file())
    rels = (p.relative_to(context).as_posix() for p in found)
    return {rel for rel in rels if not _ignored(rel, rules)}


def source_digest(service: str, root: Path | None = None) -> str:
    """Digest of what the service's image is built from, plus answers.enc."""
    root = (root or repo_root()).resolve()
    context, dockerfile = built_services(root)[service]
    entries: dict[str, bytes] = {}
    for rel in _context_files(context, _copy_sources(dockerfile)):
        entries["context/" + rel] = _normalise(context / rel)
    entries["dockerfile"] = _normalise(dockerfile)
    answers = root / ANSWERS
    entries["answers.enc"] = answers.read_bytes() if answers.is_file() else b""
    h = hashlib.sha256(FORMAT.encode() + b"\n")
    for name in sorted(entries):
        h.update(name.encode() + b"\0" + hashlib.sha256(entries[name]).hexdigest().encode() + b"\n")
    return h.hexdigest()


def source_digests(root: Path | None = None) -> dict[str, str]:
    root = (root or repo_root()).resolve()
    return {svc: source_digest(svc, root) for svc in sorted(built_services(root))}


def digest_env(root: Path | None = None) -> dict[str, str]:
    return {env_name(svc): d for svc, d in source_digests(root).items()}


def main() -> int:
    for key, value in sorted(digest_env().items()):
        sys.stdout.write(f"{key}={value}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
