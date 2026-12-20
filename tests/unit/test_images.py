"""Pull-by-default plumbing: Docker version floor and the published-image check."""
import json
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from lab import docker, images, lifecycle
from lab.errors import LabError


def _fake_versions(monkeypatch, engine, comp):
    def fake(cmd, **kwargs):
        if cmd[:2] == ["docker", "version"]:
            return subprocess.CompletedProcess(cmd, 0, engine + "\n", "")
        if cmd[:3] == ["docker", "compose", "version"]:
            return subprocess.CompletedProcess(cmd, 0, comp + "\n", "")
        raise AssertionError(cmd)
    monkeypatch.setattr(docker.subprocess, "run", fake)


@pytest.mark.parametrize("engine,comp", [("26.0.0", "2.23.0"), ("28.3.2", "2.38.2-desktop.1"),
                                         ("27.1.1", "v2.29.1")])
def test_versions_at_or_above_the_floor(monkeypatch, engine, comp):
    _fake_versions(monkeypatch, engine, comp)
    assert docker.check_versions() == (engine, comp)


@pytest.mark.parametrize("engine,comp,label", [("25.0.5", "2.30.0", "Docker Engine"),
                                               ("27.0.0", "2.22.0", "Docker Compose"),
                                               ("20.10.24", "1.29.2", "Docker Engine"),
                                               ("", "2.30.0", "Docker Engine")])
def test_versions_below_the_floor_fail_clearly(monkeypatch, engine, comp, label):
    _fake_versions(monkeypatch, engine, comp)
    with pytest.raises(LabError) as exc:
        docker.check_versions()
    assert label in exc.value.message and ("26.0" in exc.value.message or "2.23" in exc.value.message)


# --- source digests (lab/images.py) ---

COMPOSE_BASE = """services:
  web:
    build:
      context: ..
      dockerfile: svc/web/Dockerfile
  tool:
    build:
      context: ../svc/tool
  db:
    image: postgres:16-alpine
"""


def _tree(root: Path, newline: str = "\n") -> Path:
    files = {
        "compose/base.yml": COMPOSE_BASE,
        "compose/northgate.yml": "services: {}\n",
        "svc/web/Dockerfile": "FROM scratch\nCOPY svc/web/app.py /app/\nCOPY lib/ /app/lib/\nCOPY --from=x /a /b\n",
        "svc/web/app.py": "print('a')\nprint('b')\n",
        "svc/web/notes.txt": "not copied\n",
        "lib/util.py": "X = 1\n",
        "lib/__pycache__/util.pyc": "junk\n",
        ".dockerignore": "**/__pycache__\n",
        "svc/tool/Dockerfile": "FROM scratch\nCOPY . .\n",
        "svc/tool/main.go": "package main\n",
        "svc/tool/main_test.go": "package main\n",
        "svc/tool/.dockerignore": "*_test.go\n",
    }
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.replace("\n", newline).encode())
    (root / "answers.enc").write_bytes(b"sealed\r\nbytes\x00")
    return root


def test_digest_is_stable_and_ignores_line_endings(tmp_path):
    lf = _tree(tmp_path / "lf")
    crlf = _tree(tmp_path / "crlf", newline="\r\n")
    first = images.source_digests(lf)
    assert set(first) == {"web", "tool"} and all(re.fullmatch(r"[0-9a-f]{64}", d) for d in first.values())
    assert images.source_digests(lf) == first
    assert images.source_digests(crlf) == first


@pytest.mark.parametrize("rel,service", [("svc/web/app.py", "web"), ("lib/util.py", "web"),
                                         ("svc/web/Dockerfile", "web"), ("svc/tool/main.go", "tool")])
def test_digest_changes_with_a_copied_file(tmp_path, rel, service):
    root = _tree(tmp_path)
    before = images.source_digests(root)
    (root / rel).write_bytes((root / rel).read_bytes() + b"# changed\n")
    after = images.source_digests(root)
    assert after[service] != before[service]
    assert all(after[s] == before[s] for s in after if s != service)


@pytest.mark.parametrize("rel", ["svc/web/notes.txt", "lib/__pycache__/util.pyc", "svc/tool/main_test.go",
                                 "README.md"])
def test_digest_ignores_files_the_image_does_not_get(tmp_path, rel):
    root = _tree(tmp_path)
    before = images.source_digests(root)
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_bytes(b"something else\n")
    assert images.source_digests(root) == before


def test_digest_covers_answers_enc_byte_for_byte(tmp_path):
    root = _tree(tmp_path)
    before = images.source_digests(root)
    (root / "answers.enc").write_bytes(b"sealed\nbytes\x00")  # binary: CRLF is not normalised
    after = images.source_digests(root)
    assert all(after[s] != before[s] for s in after)


def test_real_checkout_has_a_digest_for_every_built_service():
    digests = images.source_digests()
    assert {"referee", "edge", "attacker", "victims", "victims-ctl", "ns-seed", "shop", "staff"} <= set(digests)
    assert images.env_name("victims-ctl") == "LAB_DIGEST_VICTIMS_CTL"
    assert images.image_name("shop", "0.1.0") == "ghcr.io/tmhsdigital/vulnlab-shop:0.1.0"


def test_images_override_labels_each_service_with_its_digest():
    data = yaml.safe_load((Path(images.repo_root()) / "compose" / "images.yml").read_text(encoding="utf-8"))
    for svc, spec in data["services"].items():
        assert spec["build"]["labels"][images.LABEL] == "${" + images.env_name(svc) + ":-}", svc


# --- checking pulled and cached images (lifecycle._plan_published_images) ---

DIGESTS = {"edge": "e" * 64, "shop": "s" * 64, "staff": "t" * 64}
# The shape of `docker compose config --format json` (trimmed): depends_on is a mapping.
CONFIG = {"name": "vulnlab", "services": {
    "edge": {"image": "edge"},
    "ns-db": {"image": "postgres"},
    "shop": {"depends_on": {"ns-db": {"condition": "service_healthy", "required": True}}},
    "staff": {"depends_on": {"ns-db": {"condition": "service_healthy", "required": True}}},
}}


class FakeDocker:
    def __init__(self, monkeypatch, arch="amd64", reachable=True, labels=None, services=None,
                 pull_rc=0, pull_err="", config_rc=0):
        self.calls = []
        self.labels = labels if labels is not None else {s: {images.LABEL: d} for s, d in DIGESTS.items()}
        self.config = services if services is not None else json.dumps(CONFIG)
        self.config_rc, self.pull_rc, self.pull_err = config_rc, pull_rc, pull_err
        self.reachable = reachable
        monkeypatch.setattr(docker, "server_arch", lambda: arch)
        monkeypatch.setattr(docker, "probe_image", self.probe)
        monkeypatch.setattr(docker, "image_labels", self.image_labels)
        monkeypatch.setattr(docker, "compose", self.compose)
        monkeypatch.setattr(images, "source_digests", lambda root=None: dict(DIGESTS))

    def probe(self, image, timeout):
        self.calls.append(["probe", image, timeout])
        return (True, "") if self.reachable else (False, "Get https://ghcr.io/v2/: dial tcp: i/o timeout")

    def compose(self, args, env=None, check=True, capture=False, echo=True, timeout=None):
        self.calls.append(list(args))
        assert check is False and echo is False  # a failed pull must not be fatal or noisy
        if "config" in args:
            assert args[-3:] == ["config", "--format", "json"]
            return subprocess.CompletedProcess(args, self.config_rc, self.config, "")
        assert timeout and "pull" in args
        return subprocess.CompletedProcess(args, self.pull_rc, None, self.pull_err)

    def image_labels(self, image):
        svc = image.rsplit("/vulnlab-", 1)[1].split(":")[0]
        assert image.endswith(":0.1.0")
        return self.labels.get(svc)


ENV = {"LAB_VERSION": "0.1.0"}
ARGV = ["--project-name", "vulnlab", "-f", "compose/images.yml"]


def _plan(services=None):
    return lifecycle._plan_published_images(ARGV, ENV, services)


def test_match_means_no_build(monkeypatch):
    fake = FakeDocker(monkeypatch)
    assert _plan() == ([], "")
    pulls = [c for c in fake.calls if "pull" in c]
    assert len(pulls) == 1 and pulls[0][-3:] == ["edge", "shop", "staff"]


def test_mismatch_means_build_with_a_reason(monkeypatch):
    labels = {"edge": {images.LABEL: "e" * 64}, "shop": {images.LABEL: "0" * 64}, "staff": {}}
    FakeDocker(monkeypatch, labels=labels)
    to_build, note = _plan()
    assert to_build == ["shop", "staff"]
    assert note == "note: building locally: shop, staff (source differs from the 0.1.0 images)"


def test_missing_images_are_built_with_the_pull_error(monkeypatch):
    FakeDocker(monkeypatch, labels={"edge": {images.LABEL: "e" * 64}}, pull_rc=1,
               pull_err="pulling shop\nError response from daemon: denied\n")
    to_build, note = _plan()
    assert to_build == ["shop", "staff"]
    assert note.count("\n") == 0 and "shop, staff (no 0.1.0 image: Error response from daemon: denied)" in note


def test_unreachable_registry_skips_the_pull_and_says_why(monkeypatch):
    fake = FakeDocker(monkeypatch, reachable=False, labels={})
    to_build, note = _plan()
    assert to_build == ["edge", "shop", "staff"] and "i/o timeout" in note
    assert not any("pull" in c for c in fake.calls)


def test_cached_matching_images_are_reused_when_the_registry_is_unreachable(monkeypatch):
    FakeDocker(monkeypatch, reachable=False)
    assert _plan() == ([], "")


def test_other_architecture_does_not_probe_or_pull(monkeypatch):
    fake = FakeDocker(monkeypatch, arch="arm64", labels={})
    to_build, note = _plan()
    assert to_build == ["edge", "shop", "staff"] and "arm64" in note
    assert [c for c in fake.calls if c[0] == "probe" or "pull" in c] == []


def test_scope_follows_the_requested_services(monkeypatch):
    fake = FakeDocker(monkeypatch, labels={})
    to_build, note = _plan(["staff"])
    assert to_build == ["staff"] and "shop" not in note and "edge" not in note
    pulls = [c for c in fake.calls if "pull" in c]
    assert pulls[0][-1:] == ["staff"]


def test_scope_falls_back_to_every_image_when_config_fails(monkeypatch):
    FakeDocker(monkeypatch, labels={}, config_rc=1, services="")
    assert _plan(["staff"])[0] == ["edge", "shop", "staff"]


# --- dependency closure (lifecycle.service_closure) ---

CLOSURE_FIXTURE = {"services": {
    "referee": {},
    "edge": {},
    "ns-mail": {},
    "ns-db": {},
    "ns-seed": {"depends_on": {"ns-db": {"condition": "service_healthy"}}},
    "staff": {"depends_on": {"ns-seed": {"condition": "service_completed_successfully"},
                             "ns-mail": {"condition": "service_healthy"}}},
    "shop": {"depends_on": {"ns-seed": {}, "ns-mail": {}}},
    "shop-cache": {"depends_on": ["shop"]},
    "victims": {"depends_on": {"ns-seed": {}, "edge": {}}},
}}


def test_closure_follows_depends_on_transitively():
    got = lifecycle.service_closure(CLOSURE_FIXTURE, ["staff", "referee", "edge", "ns-mail"])
    assert got == ["edge", "ns-db", "ns-mail", "ns-seed", "referee", "staff"]


def test_closure_accepts_list_form_and_ignores_unknown_names():
    assert lifecycle.service_closure(CLOSURE_FIXTURE, ["shop-cache", "nope"]) == [
        "ns-db", "ns-mail", "ns-seed", "shop", "shop-cache"]


def test_closure_without_roots_is_the_whole_config():
    assert lifecycle.service_closure(CLOSURE_FIXTURE, None) == sorted(CLOSURE_FIXTURE["services"])
    assert lifecycle.service_closure({}, ["staff"]) == []


# --- docker helpers ---

def test_last_line_and_labels(monkeypatch):
    assert docker.last_line("a\n\n  b  \n\n") == "b"
    assert len(docker.last_line("x" * 500)) == 160
    monkeypatch.setattr(docker, "_output", lambda cmd: '{"a": "1"}')
    assert docker.image_labels("img") == {"a": "1"}
    monkeypatch.setattr(docker, "_output", lambda cmd: "")
    assert docker.image_labels("img") is None
    monkeypatch.setattr(docker, "_output", lambda cmd: "null")
    assert docker.image_labels("img") == {}


def test_run_timeout_kills_the_command(monkeypatch):
    import sys
    proc = docker._run([sys.executable, "-c", "import time; time.sleep(30)"], "sleep", None, False,
                       capture=True, echo=False, timeout=0.5)
    assert proc.returncode == docker.TIMED_OUT and "timed out" in proc.stderr


# --- the COPY parser understands today's forms and refuses everything else ---

@pytest.mark.parametrize("text,needle", [
    ('COPY ["app.py", "/app/"]\n', "JSON-form"),
    ("COPY app.py \\\n     /app/\n", "several lines"),
    ("ADD app.py /app/\n", "ADD"),
    ("add https://example.invalid/x.tgz /x\n", "ADD"),
    ("COPY <<EOF /app/x\nhello\nEOF\n", "heredoc"),
    ("COPY --exclude=*.md . /app/\n", "--exclude"),
    ("COPY --parents a/b /app/\n", "--parents"),
    ("COPY $SRC /app/\n", "source"),
    ("COPY ../outside /app/\n", "source"),
    ("COPY app.py\n", "at least one source"),
    ("ONBUILD COPY . /app/\n", "ONBUILD"),
    ("RUN --mount=type=bind,target=/src make\n", "--mount"),
    ("# escape=`\nCOPY app.py /app/\n", "directive"),
])
def test_copy_parser_refuses_unsupported_forms(tmp_path, text, needle):
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text("FROM scratch\n" + text if not text.startswith("#") else text, encoding="utf-8")
    with pytest.raises(images.DockerfileError) as exc:
        images._copy_sources(dockerfile)
    assert needle in exc.value.message and "Dockerfile:" in exc.value.message


def test_copy_parser_accepts_the_supported_forms(tmp_path):
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text(
        "FROM golang AS build\n"
        "RUN apt-get update \\\n    && apt-get install -y curl\n"
        "copy --chown=1000:1000 --chmod=644 a.py b/ /app/\n"
        "COPY --link *.go ./\n"
        "COPY --from=build /out/x /x\n"
        "RUN --mount=type=cache,target=/root/.cache pip install x\n",
        encoding="utf-8")
    assert images._copy_sources(dockerfile) == ["a.py", "b/", "*.go"]


def test_every_dockerfile_in_the_repository_parses():
    root = images.repo_root()
    found = [p for p in root.rglob("Dockerfile")
             if not {"node_modules", ".git", "runtime"} & set(p.relative_to(root).parts)]
    assert len(found) >= 11
    for dockerfile in found:
        images._copy_sources(dockerfile)  # raises DockerfileError on any unsupported form
    built = {d for _, d in images.built_services().values()}
    assert built <= set(p.resolve() for p in found)
