"""Lifecycle operations behind `lab up/down/reset/status/attach`."""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import ipaddress
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import click

from lab import __version__, docker, images, referee_client
from lab.answers import AnswerKey
from lab.errors import LabError
from lab.flags import RuntimeState, load_state, new_seed, save_state, write_service_flags
from lab.modes import ModePlan, check_ports_free, required_ports, resolve_mode
from lab.paths import repo_root, runtime_dir
from lab.seal import load_sealed_answers

PROJECT = "vulnlab"
HOOKS_FILE = "compose/hooks.yml"
IMAGES_FILE = "compose/images.yml"
# Published images are built for this architecture only (.github/workflows/images.yml).
IMAGE_ARCH = "amd64"
NETWORKS = {"internet": "attached", "northgate-internal": "internal"}


# Login roles of the Northgate database. Each gets a per-seed password (never a tracked literal).
DB_ROLES = ("ns_app", "ns_catalog", "ns_staff", "ns_rota", "ns_owner", "ns_inventory", "ns_stock", "ns_reports",
            "lab_referee")


def db_password(name: str, seed: str) -> str:
    """Per-seed database password for `name` ("admin" is the superuser)."""
    return hashlib.sha256(f"db-{name}:{seed}".encode()).hexdigest()[:32]


def db_env(seed: str) -> dict[str, str]:
    """Compose variables carrying every database password for this seed."""
    env = {"NS_DB_ADMIN_PASSWORD": db_password("admin", seed)}
    env.update({f"NS_DB_{role.upper()}_PASSWORD": db_password(role, seed) for role in DB_ROLES})
    return env


def persona_password(name: str, seed: str) -> str:
    """Per-seed password of a simulated person's account (never a tracked literal)."""
    return hashlib.sha256(f"persona-{name}:{seed}".encode()).hexdigest()[:24]


def persona_env(seed: str, names) -> dict[str, str]:
    """Compose variables carrying each persona's password to the seeder."""
    return {f"NS_PERSONA_{n.upper()}_PASSWORD": persona_password(n, seed) for n in names}


def service_env(seed: str) -> dict[str, str]:
    """Per-seed service secrets that are not database passwords (never tracked literals)."""
    def derive(name: str, length: int) -> str:
        return hashlib.sha256(f"{name}:{seed}".encode()).hexdigest()[:length]

    return {
        "LAB_REPORTS_API_KEY": derive("reports-api-key", 12),
        "LAB_REPORTS_SHARE_KEY": derive("reports-share-key", 32),
    }


def api_token(name: str, seed: str) -> str:
    """Per-seed spreadsheet API token of a staff account: nine digits, never a tracked literal."""
    digest = hashlib.sha256(f"api-{name}:{seed}".encode()).digest()
    return f"{int.from_bytes(digest[:8], 'big') % 10**9:09d}"


def api_token_env(seed: str, names) -> dict[str, str]:
    """Compose variable carrying every staff API token to the seeder ("name:token,...")."""
    return {"NS_API_TOKENS": ",".join(f"{n}:{api_token(n, seed)}" for n in names)}


def seed_secret(seed: str) -> str:
    """Per-seed key the seeder mixes into every seeded value that acts as a credential."""
    return hashlib.sha256(f"seed-secret:{seed}".encode()).hexdigest()


def seeder_env(seed: str) -> dict[str, str]:
    """The seeder's per-seed credentials: every staff API token and the key for the other seeded secrets."""
    return {**api_token_env(seed, api_token_holders()), "NS_SEED_SECRET": seed_secret(seed)}


def tag_env(seed: str) -> dict[str, str]:
    """Per-seed values handed to the simulated people and the seeder."""
    def tag(name: str) -> str:
        return hashlib.sha256(f"{name}-tag:{seed}".encode()).hexdigest()[:24]

    return {"LAB_REPORT_TAG": tag("report"), "LAB_DESK_TAG": tag("desk"), "LAB_CONSOLE_TAG": tag("console")}


def answers_enc_path():
    return repo_root() / "answers.enc"


def load_personas() -> dict[str, str] | None:
    """Persona env vars from seed.northgate, or None while that module does not exist."""
    root = str(repo_root())
    added = root not in sys.path
    if added:
        sys.path.insert(0, root)
    try:
        try:
            spec = importlib.util.find_spec("seed.northgate")
        except ModuleNotFoundError:
            spec = None
        if spec is None:
            return None
        personas = getattr(importlib.import_module("seed.northgate"), "PERSONAS", None)
        if not personas:
            return None
        flat: dict[str, str] = {}
        for name, value in personas.items():
            if isinstance(value, dict):
                for field, item in value.items():
                    flat[f"PERSONA_{name}_{field}".upper()] = str(item)
            else:
                flat[str(name)] = str(value)
        return flat
    finally:
        if added:
            sys.path.remove(root)


def _seed_attr(name: str):
    """An attribute of seed.northgate, or None while that module (or the attribute) does not exist."""
    root = str(repo_root())
    added = root not in sys.path
    if added:
        sys.path.insert(0, root)
    try:
        try:
            if importlib.util.find_spec("seed.northgate") is None:
                return None
        except ModuleNotFoundError:
            return None
        return getattr(importlib.import_module("seed.northgate"), name, None)
    finally:
        if added:
            sys.path.remove(root)


def persona_names() -> list[str]:
    """Names of the simulated people (seed.northgate.PERSONAS), or [] while that module does not exist."""
    return sorted(_seed_attr("PERSONAS") or {})


def api_token_holders() -> list[str]:
    """Staff accounts that get a per-seed API token (seed.northgate.API_TOKEN_HOLDERS), or []."""
    return list(_seed_attr("API_TOKEN_HOLDERS") or ())


def compose_prefix(plan: ModePlan, extra_profiles: list[str] | None = None) -> list[str]:
    argv = ["--project-name", PROJECT]
    for f in plan.files:
        argv += ["-f", f.as_posix()]
    for p in [*plan.profiles, *(extra_profiles or [])]:
        argv += ["--profile", p]
    return argv


PLACEMENTS = ("host", "attacker", "attached", "internal")


def attached_containers() -> dict[str, list[str]]:
    """Containers outside this lab that are connected to a lab network, by network name."""
    found: dict[str, list[str]] = {}
    for network in NETWORKS:
        result = docker.run_docker(["network", "inspect", f"{PROJECT}_{network}", "--format",
                                    "{{range .Containers}}{{.Name}}\n{{end}}"], check=False, capture=True,
                                   echo=False)
        if result.returncode != 0:
            continue
        names = [n.strip() for n in (result.stdout or "").splitlines() if n.strip()]
        foreign = [n for n in names if not n.startswith(PROJECT + "-")]
        if foreign:
            found[network] = foreign
    return found


def current_placement(requested: str | None = None) -> str:
    """Placement to record on `up`/`reset`: the requested one, else what an attached container implies, else host."""
    if requested:
        if requested not in PLACEMENTS:
            raise LabError(f"unknown placement {requested!r} (choose from {', '.join(PLACEMENTS)})")
        return requested
    attached = attached_containers()
    if "northgate-internal" in attached:
        return NETWORKS["northgate-internal"]
    if "internet" in attached:
        return NETWORKS["internet"]
    return "host"


def _ensure_state(mode: str, arg: str | None, force_new: bool, placement: str = "host") -> RuntimeState:
    state = load_state()
    if state is None or force_new or (state.mode, state.mode_arg) != (mode, arg):
        state = RuntimeState(
            seed=new_seed(), mode=mode, mode_arg=arg,
            started_at=datetime.now(timezone.utc).isoformat(),
            placement=placement,
        )
    state.placement = placement
    save_state(state)
    return state


FIRST_RUN_FILE = "cli.json"


def first_run_seen() -> bool:
    """True once the first-run warning has been shown on this checkout (recorded under runtime/)."""
    path = runtime_dir() / FIRST_RUN_FILE
    try:
        return bool(json.loads(path.read_text(encoding="utf-8")).get("first_run_warning"))
    except (OSError, ValueError, AttributeError):
        return False


def record_first_run() -> None:
    path = runtime_dir() / FIRST_RUN_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        data = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        data = {}
    data["first_run_warning"] = datetime.now(timezone.utc).isoformat()
    path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")


def _load_key(mode: str) -> AnswerKey | None:
    if mode != "vuln" and not answers_enc_path().exists():
        return None
    return load_sealed_answers()


def image_version() -> str:
    """Tag of the published images to use: LAB_VERSION, else this CLI's version.

    `latest` (or empty) also means this CLI's version: the images must match this checkout, not the
    registry's newest release.
    """
    value = os.environ.get("LAB_VERSION", "")
    return __version__ if value in ("", "latest") else value


def _env_seconds(var: str, default: float) -> float:
    raw = os.environ.get(var, "")
    try:
        return float(raw) if raw else default
    except ValueError as exc:
        raise LabError(f"{var} must be a number of seconds, got {raw!r}") from exc


def service_closure(config: dict, roots: list[str] | None) -> list[str]:
    """Services that `compose up <roots>` starts: the roots plus their depends_on, followed transitively.

    `config` is the output of `docker compose config --format json` for the mode's files and profiles.
    With no roots (a whole-profile mode) every service in the config is returned.
    """
    defined = (config or {}).get("services") or {}
    if roots is None:
        return sorted(defined)
    seen: set[str] = set()
    stack = list(roots)
    while stack:
        name = stack.pop()
        if name in seen or name not in defined:
            continue
        seen.add(name)
        deps = defined[name].get("depends_on") or {}
        stack.extend(deps if isinstance(deps, list) else list(deps))
    return sorted(seen)


def _plan_published_images(argv: list[str], env: dict[str, str],
                           services: list[str] | None) -> tuple[list[str], str]:
    """Pull the published images for this compose command line (which includes IMAGES_FILE) and check them.

    An image is used only when it is local after the pull and its source-digest label equals this checkout's
    digest. Returns (services to build locally, one-line note, or "" when nothing needs building). A failed
    pull is never fatal: those services are built.
    """
    # `config --services <svc>` does not narrow the list, so read the whole config and follow depends_on.
    listed = docker.compose([*argv, "config", "--format", "json"], env=env, check=False, capture=True, echo=False)
    digests = images.source_digests()
    scope: list[str] = []
    if listed.returncode == 0:
        try:
            config = json.loads(listed.stdout or "{}")
        except ValueError:
            config = {}
        scope = sorted(set(service_closure(config, services)) & set(digests))
    if not scope:
        scope = sorted(digests)
    version = env["LAB_VERSION"]
    pull_problem = ""
    arch = docker.server_arch()
    if arch and arch != IMAGE_ARCH:
        pull_problem = f"published for linux/{IMAGE_ARCH} only, this Docker runs {arch}"
    else:
        reachable, detail = docker.probe_image(images.image_name(scope[0], version),
                                               _env_seconds("LAB_PULL_PROBE_TIMEOUT", 20))
        if not reachable:
            pull_problem = detail or "the registry did not answer"
        else:
            click.echo(f"pulling the published images (version {version}); use --build to build locally")
            pulled = docker.compose([*argv, "pull", "--quiet", "--ignore-pull-failures", *scope], env=env,
                                    check=False, echo=False, timeout=_env_seconds("LAB_PULL_TIMEOUT", 1800))
            if pulled.returncode != 0:
                pull_problem = docker.last_line(pulled.stderr) or "the pull failed"
    missing, differs = [], []
    for svc in scope:
        labels = docker.image_labels(images.image_name(svc, version))
        if labels is None:
            missing.append(svc)
        elif labels.get(images.LABEL) != digests[svc]:
            differs.append(svc)
    parts = []
    if differs:
        parts.append(f"{', '.join(differs)} (source differs from the {version} images)")
    if missing:
        why = pull_problem or "not published for this version"
        parts.append(f"{', '.join(missing)} (no {version} image: {why})")
    note = f"note: building locally: {'; '.join(parts)}" if parts else ""
    return [*differs, *missing], note


def is_loopback(address: str) -> bool:
    if address.strip().lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(address.strip().strip("[]")).is_loopback
    except ValueError:
        return False


def bind_address(expose_lan: bool) -> str:
    """The address the published ports bind to.

    Loopback by default. Anything else (from --expose-lan, or a non-loopback LAB_BIND) exposes the lab to the
    network, so it needs --expose-lan, whose confirmation the CLI asks for.
    """
    requested = os.environ.get("LAB_BIND", "").strip()
    if expose_lan:
        return requested if requested and not is_loopback(requested) else "0.0.0.0"
    if requested and not is_loopback(requested):
        raise LabError(f"LAB_BIND={requested} is not a loopback address; binding beyond localhost needs "
                       "`lab up --expose-lan` and its confirmation")
    return requested or "127.0.0.1"


def up(mode: str, arg: str | None, *, build: bool = False, expose_lan: bool = False,
       test_hooks: bool = False, attacker: bool = False, force_new_seed: bool = False,
       placement: str | None = None) -> None:
    """Start a mode. Without `build`, pull the published images and fall back to a local build.

    The recorded placement becomes `placement` if given, else what a still-attached container implies,
    else host: an earlier `lab attach` never silently re-scopes later scores.
    """
    key = _load_key(mode)
    plan = resolve_mode(mode, arg, key)
    docker.preflight()
    docker.check_versions()
    bind = bind_address(expose_lan)
    check_ports_free(required_ports(test_hooks), bind=bind)
    state = _ensure_state(mode, arg, force_new_seed, current_placement(placement))
    if state.placement != "host":
        click.echo(f"placement: {state.placement}" + ("" if placement else " (a container is attached to the lab)"))
    # Compose bind-mounts this directory; create it first so docker never makes it root-owned.
    (runtime_dir() / "flags").mkdir(parents=True, exist_ok=True)
    if key is not None:
        write_service_flags(key, state.seed, runtime_dir() / "flags")
    else:
        click.echo("note: answers.enc not found; skipping flag generation")
    personas = load_personas()
    if not personas:
        click.echo("warning: no personas defined; the simulated people cannot sign in")
    names = persona_names()
    if personas:
        personas.update({f"PERSONA_{n.upper()}_PASSWORD": persona_password(n, state.seed) for n in names})
    # Always written, so the simulated-people services never start against a missing file.
    lines = "".join(f"{k}={v}\n" for k, v in (personas or {}).items())
    (runtime_dir() / "personas.env").write_text(lines, encoding="utf-8")
    env = {
        "LAB_BIND": bind,
        "LAB_HTTP_PORT": os.environ.get("LAB_HTTP_PORT") or "80",
        "LAB_REFEREE_PORT": os.environ.get("LAB_REFEREE_PORT") or "8099",
        "LAB_HOOKS_PORT": os.environ.get("LAB_HOOKS_PORT") or "8098",
        "LAB_TEST_HOOKS": "1" if test_hooks else "0",
        # The mail helper gets only the owner's address, not the whole personas file.
        "PERSONA_INBOX_EMAIL": (personas or {}).get("PERSONA_INBOX_EMAIL", ""),
        # Per-seed value handed to the simulated people and the seeder.
        **tag_env(state.seed),
        # Per-seed database passwords: the superuser (also refused over the network) and every app role.
        **db_env(state.seed),
        **service_env(state.seed),
        **persona_env(state.seed, names),
        # Per-seed staff API tokens and the key mixed into every other seeded credential.
        **seeder_env(state.seed),
        # Relative to compose/ (the compose project directory); the placeholder is a tracked empty file.
        "LAB_BUNDLE_PATH": "../answers.enc" if answers_enc_path().exists() else "../referee/empty.enc",
        "LAB_VERSION": image_version(),
    }
    profiles = ["attacker"] if attacker else None
    if attacker and plan.services is not None and "attacker" not in plan.services:
        # A service list limits `compose up` to those services, so name the attacker explicitly.
        plan.services.append("attacker")
    hooks = [Path(HOOKS_FILE)] if test_hooks else []
    if build:
        # Build everything from this checkout under the plain local image names.
        plan.files.extend(hooks)
        argv = compose_prefix(plan, profiles)
        docker.compose([*argv, "up", "-d", "--wait", "--build", *(plan.services or [])], env=env)
    else:
        # Published images, checked against this checkout; whatever does not match is built locally
        # (labelled with this checkout's digest, so the next start can reuse it).
        env.update(images.digest_env())
        plan.files.append(Path(IMAGES_FILE))
        # hooks.yml adds the control network and publishes the hook port for the victims service.
        plan.files.extend(hooks)
        argv = compose_prefix(plan, profiles)
        to_build, note = _plan_published_images(argv, env, plan.services)
        if note:
            click.echo(note)
        if to_build:
            docker.compose([*argv, "build", *to_build], env=env)
        docker.compose([*argv, "up", "-d", "--wait", "--no-build", *(plan.services or [])], env=env)
    referee_client.reload_best_effort(f"http://127.0.0.1:{env['LAB_REFEREE_PORT']}")


def _down_prefix() -> list[str]:
    # Include the opt-in attacker profile so status/down also see its container.
    return compose_prefix(resolve_mode("full", None, None), ["attacker"])


def down() -> None:
    docker.preflight()
    docker.compose([*_down_prefix(), "down", "--remove-orphans"])


def reset(**up_options) -> None:
    state = load_state()
    if state is None:
        raise LabError("nothing to reset: the lab has not been started (run `lab up` first)")
    bind_address(bool(up_options.get("expose_lan")))  # refuse a non-loopback LAB_BIND before wiping anything
    docker.preflight()
    # Decided before the wipe, while an attached container is still connected.
    up_options["placement"] = current_placement(up_options.get("placement"))
    docker.compose([*_down_prefix(), "down", "-v", "--remove-orphans"])
    up(state.mode, state.mode_arg, force_new_seed=True, **up_options)


_UNITS = {"b": 1, "kib": 1024, "mib": 1024**2, "gib": 1024**3, "tib": 1024**4,
          "kb": 1000, "mb": 1000**2, "gb": 1000**3, "tb": 1000**4}


def _to_bytes(text: str) -> float:
    m = re.fullmatch(r"([\d.]+)\s*([A-Za-z]+)", text.strip())
    if not m or m.group(2).lower() not in _UNITS:
        return 0.0
    return float(m.group(1)) * _UNITS[m.group(2).lower()]


def _fmt(n: float) -> str:
    return f"{n / 1024**3:.2f}GiB" if n >= 1024**3 else f"{n / 1024**2:.0f}MiB"


def status() -> None:
    docker.preflight()
    docker.compose([*_down_prefix(), "ps"])
    out = docker.run_docker(
        ["stats", "--no-stream", "--format", "{{.Name}} {{.MemUsage}}"], capture=True).stdout or ""
    total = 0.0
    click.echo("Memory:")
    for line in out.splitlines():
        name, _, usage = line.partition(" ")
        if not name.startswith(PROJECT + "-"):
            continue
        used = usage.split("/")[0]
        total += _to_bytes(used)
        click.echo(f"  {name}  {used.strip()}")
    click.echo(f"Total: {_fmt(total)}")


def attach(container: str, network: str) -> None:
    state = load_state()
    if state is None:
        raise LabError("the lab has not been started (run `lab up` first)")
    docker.preflight()
    docker.run_docker(["network", "connect", f"{PROJECT}_{network}", container])
    state.placement = NETWORKS[network]
    save_state(state)
