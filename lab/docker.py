import json
import os
import re
import shutil
import subprocess
import sys
import threading
from collections import deque

from lab.errors import LabError
from lab.paths import repo_root

_TIMEOUT = 10
_TAIL_LINES = 20
# The reports service mounts a volume `subpath`, which needs these versions (see compose/northgate.yml).
MIN_ENGINE = (26, 0)
MIN_COMPOSE = (2, 23)


def _ok(cmd: list[str]) -> bool:
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, timeout=_TIMEOUT
        ).returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


def preflight() -> None:
    if shutil.which("docker") is None:
        raise LabError("Docker was not found. Install Docker Desktop or Docker Engine and retry.")
    if not _ok(["docker", "info"]):
        raise LabError("Docker is installed but not running. Start Docker and retry.")
    if not _ok(["docker", "compose", "version"]):
        raise LabError("Docker Compose v2 is required. Upgrade Docker or install the compose plugin.")


def _output(cmd: list[str]) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=_TIMEOUT)
    except (subprocess.TimeoutExpired, OSError):
        return ""
    return (proc.stdout or "").strip() if proc.returncode == 0 else ""


def _parse_version(text: str) -> tuple[int, int] | None:
    m = re.search(r"(\d+)\.(\d+)", text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def versions() -> tuple[str, str]:
    """(Docker Engine version, Compose version) as reported, or "" when unknown."""
    return (_output(["docker", "version", "--format", "{{.Server.Version}}"]),
            _output(["docker", "compose", "version", "--short"]))


def check_versions() -> tuple[str, str]:
    """Fail early when Docker Engine or Compose is older than the lab needs."""
    engine, comp = versions()
    for label, text, floor in (("Docker Engine", engine, MIN_ENGINE), ("Docker Compose", comp, MIN_COMPOSE)):
        found = _parse_version(text)
        want = ".".join(map(str, floor))
        if found is None:
            raise LabError(f"could not read the {label} version; the lab needs {label} {want} or newer")
        if found < floor:
            raise LabError(f"{label} {text} is too old; the lab needs {label} {want} or newer. Upgrade Docker and retry.")
    return engine, comp


def server_arch() -> str:
    """CPU architecture of the Docker daemon (e.g. amd64, arm64), or "" when unknown."""
    return _output(["docker", "version", "--format", "{{.Server.Arch}}"])


def image_labels(image: str) -> dict[str, str] | None:
    """Labels of a local image ({} when it has none), or None when the image is not in the local store."""
    text = _output(["docker", "image", "inspect", "--format", "{{json .Config.Labels}}", image])
    if not text:
        return None
    try:
        labels = json.loads(text)
    except ValueError:
        return None
    return labels if isinstance(labels, dict) else {}


def probe_image(image: str, timeout: float) -> tuple[bool, str]:
    """Ask the registry for an image's manifest (no download). Returns (reachable, last stderr line)."""
    proc = _run(["docker", "manifest", "inspect", image], "manifest inspect", None, False,
                capture=True, echo=False, timeout=timeout)
    return proc.returncode == 0, last_line(proc.stderr)


def last_line(text: str | None, limit: int = 160) -> str:
    """Last non-empty line of command output, shortened for a one-line message."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    line = lines[-1] if lines else ""
    return line if len(line) <= limit else line[: limit - 3] + "..."


def _verb(args: list[str]) -> str:
    """First non-option token of a compose command line, for error messages."""
    skip = False
    for a in args:
        if skip:
            skip = False
        elif a in ("--project-name", "-f", "--profile", "-p"):
            skip = True
        elif not a.startswith("-"):
            return a
    return args[0] if args else ""


TIMED_OUT = 124


def _run(cmd: list[str], label: str, env: dict[str, str] | None, check: bool,
         capture: bool, echo: bool = True, timeout: float | None = None) -> subprocess.CompletedProcess:
    """Run cmd; stream stderr live to ours (unless echo is False), keep its tail for error messages.

    With `timeout` (seconds) the command is killed when it runs longer, and the return code is TIMED_OUT.
    """
    full_env = {**os.environ, **(env or {})}
    try:
        proc = subprocess.Popen(
            cmd, cwd=repo_root(), env=full_env, text=True, errors="replace",
            stdout=subprocess.PIPE if capture else None, stderr=subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise LabError("Docker was not found. Install Docker Desktop or Docker Engine and retry.") from exc
    tail: deque[str] = deque(maxlen=_TAIL_LINES)

    def pump() -> None:
        for line in proc.stderr:
            if echo:
                sys.stderr.write(line)
                sys.stderr.flush()
            tail.append(line.rstrip("\n"))

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    expired = threading.Event()

    def expire() -> None:
        expired.set()
        proc.kill()

    timer = threading.Timer(timeout, expire) if timeout else None
    if timer:
        timer.daemon = True
        timer.start()
    out = proc.stdout.read() if capture else None
    rc = proc.wait()
    if timer:
        timer.cancel()
    reader.join()
    for stream in (proc.stdout, proc.stderr):
        if stream is not None:
            stream.close()
    if expired.is_set():
        rc = TIMED_OUT
        tail.append(f"timed out after {timeout:g} s")
    if check and rc != 0:
        text = "\n".join(tail).strip()
        raise LabError(f"docker {label} failed:\n{text}" if text else f"docker {label} failed")
    return subprocess.CompletedProcess(cmd, rc, out, "\n".join(tail))


def compose(
    args: list[str],
    env: dict[str, str] | None = None,
    check: bool = True,
    capture: bool = False,
    echo: bool = True,
    timeout: float | None = None,
) -> subprocess.CompletedProcess:
    return _run(["docker", "compose", *args], f"compose {_verb(args)}", env, check, capture=capture, echo=echo,
                timeout=timeout)


def run_docker(args: list[str], check: bool = True, capture: bool = False,
               echo: bool = True) -> subprocess.CompletedProcess:
    """Run a plain `docker` command (not compose); `echo=False` keeps its stderr off the console."""
    return _run(["docker", *args], args[0] if args else "", None, check, capture, echo)
