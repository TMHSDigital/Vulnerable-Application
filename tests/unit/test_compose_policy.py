import re
from pathlib import Path

import pytest
import yaml

COMPOSE_DIR = Path(__file__).resolve().parents[2] / "compose"


def _compose_files(directory: Path) -> list[Path]:
    return sorted([*directory.glob("*.yml"), *directory.glob("*.yaml")])


FILES = _compose_files(COMPOSE_DIR)
MASQ = "com.docker.network.bridge.enable_ip_masquerade"


def _load(path):
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


# compose/images.yml only names the published image of each service (test_images_override_is_narrow).
IMAGES_OVERRIDE = "images.yml"


def _services():
    for path in FILES:
        if path.name == IMAGES_OVERRIDE:
            continue
        for name, svc in (_load(path).get("services") or {}).items():
            yield path.name, name, svc


def test_images_override_is_narrow():
    """The published-images override may set only `image` and build labels, never ports or networks."""
    data = _load(COMPOSE_DIR / IMAGES_OVERRIDE)
    assert set(data) <= {"services"} | {k for k in data if k.startswith("x-")}
    for name, svc in data["services"].items():
        assert set(svc) <= {"image", "build"}, name
        assert set(svc.get("build") or {}) <= {"labels"}, name


def test_compose_files_present_and_parse():
    assert {p.name for p in FILES} >= {"base.yml", "northgate.yml"}
    for path in FILES:
        assert isinstance(_load(path), dict), path


def test_base_defines_the_four_networks():
    nets = _load(COMPOSE_DIR / "base.yml")["networks"]
    assert set(nets) == {"internet", "edge-uplink", "control", "northgate-internal", "mgmt", "victims-link"}
    for name in ("edge-uplink", "control"):
        assert nets[name]["driver"] == "bridge"
        assert nets[name]["driver_opts"][MASQ] == "false"
    for name in ("internet", "northgate-internal", "mgmt", "victims-link"):
        assert nets[name]["internal"] is True


def test_every_service_has_limits():
    for fname, name, svc in _services():
        limits = (svc.get("deploy") or {}).get("resources", {}).get("limits", {})
        assert limits.get("memory"), f"{fname}:{name} lacks memory limit"
        assert limits.get("cpus"), f"{fname}:{name} lacks cpus limit"


# Published on loopback whatever LAB_BIND or --expose-lan says.
LOOPBACK_ONLY = {"referee"}


def test_ports_bind_variable():
    for fname, name, svc in _services():
        for port in svc.get("ports") or []:
            prefix = "127.0.0.1:" if name in LOOPBACK_ONLY else "${LAB_BIND:-127.0.0.1}:"
            assert str(port).startswith(prefix), f"{fname}:{name} {port}"


def test_referee_is_published_on_loopback_only():
    ports = _load(COMPOSE_DIR / "base.yml")["services"]["referee"]["ports"]
    assert ports == ["127.0.0.1:${LAB_REFEREE_PORT:-8099}:8000"]


def test_networks_no_egress():
    for path in FILES:
        for name, net in (_load(path).get("networks") or {}).items():
            net = net or {}
            masq = (net.get("driver_opts") or {}).get(MASQ)
            assert net.get("internal") is True or masq == "false", f"{path.name}:{name}"


def _attached(network):
    out = set()
    for _, name, svc in _services():
        nets = svc.get("networks") or []
        if network in nets:
            out.add(name)
    return out


def test_only_uplink_and_control_are_not_internal():
    for path in FILES:
        for name, net in (_load(path).get("networks") or {}).items():
            if name in ("edge-uplink", "control"):
                continue
            assert (net or {}).get("internal") is True, f"{path.name}:{name}"


def _attached_in(network, fname):
    return {name for f, name, svc in _services() if f == fname and network in (svc.get("networks") or [])}


def test_uplink_and_control_membership():
    # control is referee's; the mail helper joins it only through the hooks override.
    assert _attached("edge-uplink") == {"edge"}
    assert _attached("control") == {"referee", "victims-ctl"}
    assert _attached_in("control", "base.yml") == {"referee"}
    assert _attached_in("control", "hooks.yml") == {"victims-ctl"}


def test_browser_container_never_touches_mgmt_or_control():
    for _, name, svc in _services():
        if name == "victims":
            assert set(svc["networks"]) == {"internet", "victims-link"}


def test_victims_link_is_internal_and_shared_by_the_pair_only():
    nets = _load(COMPOSE_DIR / "base.yml")["networks"]
    assert nets["victims-link"]["internal"] is True
    assert _attached("victims-link") == {"victims", "victims-ctl"}


def test_helper_is_small_and_init_is_on():
    svcs = _load(COMPOSE_DIR / "base.yml")["services"]
    assert svcs["victims-ctl"]["deploy"]["resources"]["limits"]["memory"] == "64M"
    assert float(svcs["victims-ctl"]["deploy"]["resources"]["limits"]["cpus"]) <= 0.25
    assert svcs["victims"]["init"] is True and svcs["victims-ctl"]["init"] is True


def test_hooks_override_is_narrow():
    hooks = _load(COMPOSE_DIR / "hooks.yml")
    base = _load(COMPOSE_DIR / "base.yml")["services"]["victims-ctl"]
    assert set(hooks["services"]) == {"victims-ctl"}
    override = hooks["services"]["victims-ctl"]
    assert set(override) <= {"networks", "ports", "deploy"}
    assert set(override["networks"]) == set(base["networks"]) | {"control"}
    assert override["deploy"] == base["deploy"]
    assert [str(p).split(":")[0:2] for p in override["ports"]] == [["${LAB_BIND", "-127.0.0.1}"]]


def test_helper_gets_only_the_owner_address():
    svc = _load(COMPOSE_DIR / "base.yml")["services"]["victims-ctl"]
    assert "env_file" not in svc
    assert set(svc["environment"]) == {"LAB_TEST_HOOKS", "PERSONA_INBOX_EMAIL"}
    deps = svc["depends_on"]
    assert deps["victims"]["condition"] == "service_healthy"
    # no dependency cycle: the browser container does not wait for the helper
    assert "victims-ctl" not in _load(COMPOSE_DIR / "base.yml")["services"]["victims"]["depends_on"]


def test_victims_waits_for_seed_and_edge():
    deps = _load(COMPOSE_DIR / "base.yml")["services"]["victims"]["depends_on"]
    assert deps["ns-seed"]["condition"] == "service_completed_successfully"
    assert "edge" in deps


def test_public_hostnames_are_edge_aliases_on_internet():
    edge = _load(COMPOSE_DIR / "base.yml")["services"]["edge"]
    assert set(edge["networks"]["internet"]["aliases"]) == {"shop.northgate.test", "staff.northgate.test"}


SOCKET_VOLUME = "ng-db-socket"
SOCKET_OWNERS = {"ns-db", "ns-seed"}


def _volume_source(vol) -> str:
    return str(vol.get("source")) if isinstance(vol, dict) else str(vol).split(":")[0]


def _socket_violations(directory: Path) -> list[str]:
    """Policy: no service may use volumes_from (no lab service needs it, and it
    can reach the volume indirectly), and only the owners mount the volume."""
    problems = []
    for path in _compose_files(directory):
        for name, svc in (_load(path).get("services") or {}).items():
            svc = svc or {}
            if "volumes_from" in svc:
                problems.append(f"{path.name}:{name} uses volumes_from")
            if name in SOCKET_OWNERS:
                continue
            for vol in svc.get("volumes") or []:
                if _volume_source(vol) == SOCKET_VOLUME:
                    problems.append(f"{path.name}:{name} mounts {SOCKET_VOLUME}")
    return problems


def _write_compose(directory: Path, filename: str, extra: dict) -> None:
    owners = {name: {"volumes": [f"{SOCKET_VOLUME}:/var/run/postgresql"]} for name in SOCKET_OWNERS}
    (directory / filename).write_text(yaml.safe_dump({"services": {**owners, **extra}}), encoding="utf-8")


@pytest.mark.parametrize("filename, extra", [
    ("a.yml", {"x": {"volumes": [f"{SOCKET_VOLUME}:/s"]}}),
    ("a.yml", {"x": {"volumes": [{"type": "volume", "source": SOCKET_VOLUME, "target": "/s"}]}}),
    ("a.yaml", {"x": {"volumes": [f"{SOCKET_VOLUME}:/s:ro"]}}),
    ("a.yml", {"x": {"volumes_from": ["ns-db"]}}),
    ("a.yml", {"x": {"volumes_from": ["service:ns-seed:ro"]}}),
    ("a.yml", {"x": {"volumes_from": ["container:vulnlab-ns-db-1"]}}),
    ("a.yml", {"y": {"volumes_from": ["ns-db"]}, "x": {"volumes_from": ["y"]}}),
    ("a.yml", {"z": {"volumes_from": ["y"]}, "y": {"volumes_from": ["x"]},
               "x": {"volumes": [f"{SOCKET_VOLUME}:/s"]}}),
])
def test_socket_policy_rejects(tmp_path, filename, extra):
    _write_compose(tmp_path, filename, extra)
    assert _socket_violations(tmp_path)


def test_socket_policy_accepts_the_legitimate_layout(tmp_path):
    _write_compose(tmp_path, "a.yml", {"x": {"volumes": ["ng-staff-data:/s", {"type": "volume",
                                                                               "source": "other", "target": "/o"}]}})
    _write_compose(tmp_path, "b.yaml", {})
    assert _socket_violations(tmp_path) == []


def test_compose_glob_covers_both_extensions(tmp_path):
    for name in ("a.yml", "b.yaml", "c.json"):
        (tmp_path / name).write_text("{}", encoding="utf-8")
    assert [p.name for p in _compose_files(tmp_path)] == ["a.yml", "b.yaml"]


def test_db_socket_volume_is_only_mounted_by_db_and_seeder():
    assert _socket_violations(COMPOSE_DIR) == []
    mounting = {name for _, name, svc in _services()
                if any(_volume_source(v) == SOCKET_VOLUME for v in (svc or {}).get("volumes") or [])}
    assert mounting == SOCKET_OWNERS


def test_staff_portal_service_shape():
    staff = _load(COMPOSE_DIR / "northgate.yml")["services"]["staff"]
    assert set(staff["networks"]) == {"internet", "northgate-internal"}
    assert "ports" not in staff
    assert staff["depends_on"]["ns-seed"]["condition"] == "service_completed_successfully"
    limits = staff["deploy"]["resources"]["limits"]
    assert (limits["memory"], limits["cpus"]) == ("256M", "0.5")
    assert staff["volumes"] == ["ng-staff-data:/srv/staff"]


def test_inventory_service_shape():
    svcs = _load(COMPOSE_DIR / "northgate.yml")["services"]
    assert "inventory-stub" not in svcs
    inv = svcs["inventory-api"]
    assert inv["networks"] == {"northgate-internal": {"aliases": ["inventory.northgate.internal"]}}
    assert "ports" not in inv
    assert inv["init"] is True
    assert inv["depends_on"]["ns-seed"]["condition"] == "service_completed_successfully"
    limits = inv["deploy"]["resources"]["limits"]
    assert (limits["memory"], limits["cpus"]) == ("128M", "0.25")
    assert inv["volumes"] == ["ng-inventory-data:/data:ro"]


def test_reports_service_shape():
    svcs = _load(COMPOSE_DIR / "northgate.yml")["services"]
    rep = svcs["reports"]
    assert rep["networks"] == {"northgate-internal": {"aliases": ["reports.northgate.internal"]}}
    assert "ports" not in rep
    assert rep["init"] is True
    assert rep["cap_drop"] == ["ALL"] and rep["security_opt"] == ["no-new-privileges:true"]
    assert rep["depends_on"]["ns-seed"]["condition"] == "service_completed_successfully"
    limits = rep["deploy"]["resources"]["limits"]
    assert (limits["memory"], limits["cpus"]) == ("192M", "0.5")
    vols = rep["volumes"]
    assert vols[0] == "ng-reports-data:/srv/reports"
    # Only the portal's exchange folder is shared: never the rest of the staff volume (its proofs).
    assert vols[1] == {"type": "volume", "source": "ng-staff-data", "target": "/srv/shared",
                       "volume": {"subpath": "shared"}}
    assert len(vols) == 2
    env = dict(_env_items(rep))
    for key in ("API_KEY", "SHARE_KEY", "DB_PASSWORD", "DB_OWNER_PASSWORD"):
        assert env[key].startswith("${") and env[key].endswith(":-}"), key


def test_only_the_reports_service_shares_the_staff_volume():
    users = {name for _, name, svc in _services()
             if any(_volume_source(v) == "ng-staff-data" for v in (svc or {}).get("volumes") or [])}
    assert users == {"staff", "ns-seed", "reports"}


INIT_DIR = COMPOSE_DIR.parent / "services" / "ns-db" / "init"
# The shape the role passwords had when they were tracked literals.
RETIRED_PASSWORD = re.compile(r"(?<![0-9A-Za-z])(?:app|cat|stf|rot|own|ref|inv|stk)-[0-9a-f]{16}(?![0-9a-f])")
URL_CREDENTIAL = re.compile(r"://[^:/@\s]+:([^@\s]*)@")


def _env_items(svc):
    env = svc.get("environment") or {}
    if isinstance(env, dict):
        return [(k, "" if v is None else str(v)) for k, v in env.items()]
    return [tuple(str(item).split("=", 1)) if "=" in str(item) else (str(item), "") for item in env]


def test_no_database_password_literals_in_compose():
    for fname, name, svc in _services():
        for key, value in _env_items(svc):
            if "PASSWORD" in key.upper():
                assert value.startswith("${"), f"{fname}:{name} {key} is a literal"
            for m in URL_CREDENTIAL.finditer(value):
                assert m.group(1).startswith("${"), f"{fname}:{name} {key} has a literal credential"
    for path in FILES:
        assert not RETIRED_PASSWORD.search(path.read_text(encoding="utf-8")), path.name


def test_no_database_password_literals_in_db_init():
    files = sorted(p for p in INIT_DIR.iterdir() if p.is_file())
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"PASSWORD\s+'", text, re.I), path.name
        assert not RETIRED_PASSWORD.search(text), path.name


def test_policy_catches_a_literal(tmp_path):
    assert RETIRED_PASSWORD.search("PGPASSWORD: app-5e2b8f0c91a74d36")
    assert URL_CREDENTIAL.search("postgres://u:secret@db:5432/x").group(1) == "secret"
    assert not URL_CREDENTIAL.search("postgres://u:${X:-}@db/x").group(1).startswith("s")


def test_mail_ui_listens_only_on_the_management_network():
    import yaml
    from pathlib import Path
    base = yaml.safe_load((Path(__file__).resolve().parents[2] / "compose" / "base.yml").read_text(encoding="utf-8"))
    svc = base["services"]["ns-mail"]
    alias = svc["environment"]["MP_UI_BIND_ADDR"].rsplit(":", 1)[0]
    assert alias in svc["networks"]["mgmt"]["aliases"]
    for name, net in svc["networks"].items():
        if name != "mgmt":
            assert alias not in ((net or {}).get("aliases") or []), name


# ---- sandbox policy: nothing in the lab may reach the host or the Docker daemon ----

# Host paths each service may bind-mount (all read-only). Anything else is a host mount and is refused.
ALLOWED_BINDS = {
    "referee": {"../runtime/state.json", "${LAB_BUNDLE_PATH:-../referee/empty.enc}"},
    "ns-db": {"../services/ns-db/init"},
    "ns-seed": {"../runtime/flags"},
}
# Capabilities a service may add back after dropping them all (and why it needs them).
ALLOWED_CAP_ADD = {
    "edge": {"CHOWN", "SETGID", "SETUID", "NET_BIND_SERVICE"},                      # nginx master as root
    "ns-db": {"CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID"},               # postgres entrypoint
    "ns-seed": {"CHOWN", "DAC_OVERRIDE", "FOWNER"},                                 # writes seeded files
    "staff": {"AUDIT_WRITE", "CHOWN", "DAC_OVERRIDE", "FOWNER", "KILL", "NET_BIND_SERVICE", "SETGID", "SETUID"},
    "inventory-api": {"SETGID", "SETUID"},                                          # drops to uid 65532
}
# Services that keep Docker's default capability set, and services that may gain privileges (setuid).
KEEPS_DEFAULT_CAPS = {"attacker"}        # scanners need raw sockets; it is the player's own box
MAY_GAIN_PRIVILEGES = {"staff"}          # the portal's sudo rule
HOST_NAMESPACE_KEYS = ("network_mode", "pid", "ipc", "uts", "userns_mode", "cgroup")
BANNED_KEYS = ("privileged", "devices", "device_cgroup_rules", "volumes_from", "extends", "cgroup_parent",
               "sysctls", "security_opt_unconfined")
NAMED_VOLUME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


def _mounts(svc):
    """(kind, source, read_only) for each volume of a service; kind is "volume" or "bind"."""
    for vol in svc.get("volumes") or []:
        if isinstance(vol, dict):
            kind = vol.get("type", "volume")
            yield ("bind" if kind == "bind" else kind), str(vol.get("source", "")), bool(vol.get("read_only"))
            continue
        text = str(vol)
        if text.startswith("${"):
            source, _, rest = text.partition("}:")
            source += "}"
        else:
            source, _, rest = text.partition(":")
        parts = rest.split(":")
        kind = "volume" if NAMED_VOLUME.fullmatch(source) else "bind"
        yield kind, source, len(parts) > 1 and "ro" in parts[-1].split(",")


def _sandbox_violations(directory: Path) -> list[str]:
    problems = []
    for path in _compose_files(directory):
        data = _load(path)
        for vname, vol in (data.get("volumes") or {}).items():
            vol = vol or {}
            if vol.get("driver_opts") or vol.get("external") or vol.get("driver") not in (None, "local"):
                problems.append(f"{path.name}: volume {vname} is not a plain named volume")
        for name, svc in (data.get("services") or {}).items():
            svc = svc or {}
            where = f"{path.name}:{name}"
            for key in BANNED_KEYS:
                if key in svc:
                    problems.append(f"{where} sets {key}")
            for key in HOST_NAMESPACE_KEYS:
                if key in svc:
                    problems.append(f"{where} sets {key}: {svc[key]}")
            for opt in svc.get("security_opt") or []:
                if "unconfined" in str(opt) or str(opt).startswith(("label:disable", "label=disable")):
                    problems.append(f"{where} security_opt {opt}")
            for kind, source, read_only in _mounts(svc):
                if "docker.sock" in source or source.startswith(("/var/run", "/run", "/proc", "/sys", "/dev")):
                    problems.append(f"{where} mounts {source}")
                elif kind == "bind" and (source not in ALLOWED_BINDS.get(name, set()) or not read_only):
                    problems.append(f"{where} bind-mounts {source}{'' if read_only else ' read-write'}")
                elif kind not in ("bind", "volume"):
                    problems.append(f"{where} mounts a {kind}")
            added = set(svc.get("cap_add") or [])
            if added - ALLOWED_CAP_ADD.get(name, set()):
                problems.append(f"{where} adds {sorted(added - ALLOWED_CAP_ADD.get(name, set()))}")
    return problems


def test_lab_services_meet_the_sandbox_policy():
    assert _sandbox_violations(COMPOSE_DIR) == []


def _merged_services():
    merged: dict[str, dict] = {}
    for _, name, svc in _services():
        merged.setdefault(name, {}).update({k: v for k, v in (svc or {}).items() if k != "deploy"})
        if "deploy" in (svc or {}):
            merged[name]["deploy"] = svc["deploy"]
    return merged


def test_every_service_drops_capabilities_and_caps_processes():
    for name, svc in _merged_services().items():
        limits = svc["deploy"]["resources"]["limits"]
        assert 16 <= int(limits.get("pids", 0)) <= 1024, f"{name} has no process limit"
        if name in KEEPS_DEFAULT_CAPS:
            assert "cap_add" not in svc, name
        else:
            assert svc.get("cap_drop") == ["ALL"], f"{name} keeps default capabilities"
        if name not in MAY_GAIN_PRIVILEGES:
            assert "no-new-privileges:true" in (svc.get("security_opt") or []), f"{name} may gain privileges"


@pytest.mark.parametrize("svc", [
    {"privileged": True},
    {"volumes": ["/var/run/docker.sock:/var/run/docker.sock"]},
    {"volumes": [{"type": "bind", "source": "/var/run/docker.sock", "target": "/d"}]},
    {"volumes": ["/:/host:ro"]},
    {"volumes": ["../runtime/flags:/flags"]},                      # allowed path, but only to ns-seed and read-only
    {"volumes": ["~/secrets:/s:ro"]},
    {"volumes": [{"type": "bind", "source": "../runtime", "target": "/r", "read_only": True}]},
    {"network_mode": "host"},
    {"pid": "host"},
    {"ipc": "host"},
    {"userns_mode": "host"},
    {"devices": ["/dev/kvm:/dev/kvm"]},
    {"cap_add": ["SYS_ADMIN"]},
    {"cap_add": ["NET_ADMIN"]},
    {"security_opt": ["seccomp:unconfined"]},
    {"security_opt": ["apparmor=unconfined"]},
    {"extends": {"service": "x"}},
    {"volumes_from": ["ns-db"]},
])
def test_sandbox_policy_rejects(tmp_path, svc):
    (tmp_path / "a.yml").write_text(yaml.safe_dump({"services": {"x": svc}}), encoding="utf-8")
    assert _sandbox_violations(tmp_path)


@pytest.mark.parametrize("volume", [
    {"driver_opts": {"type": "none", "o": "bind", "device": "/"}},
    {"external": True},
    {"driver": "some-plugin"},
])
def test_sandbox_policy_rejects_host_backed_named_volumes(tmp_path, volume):
    (tmp_path / "a.yml").write_text(yaml.safe_dump({"services": {"x": {"volumes": ["v:/v"]}}, "volumes": {"v": volume}}),
                                    encoding="utf-8")
    assert _sandbox_violations(tmp_path)


def test_sandbox_policy_accepts_the_allowed_forms(tmp_path):
    services = {
        "ns-seed": {"volumes": ["../runtime/flags:/flags:ro", "ng-x:/vol/x"], "cap_drop": ["ALL"],
                    "cap_add": ["CHOWN"]},
        "referee": {"volumes": ["${LAB_BUNDLE_PATH:-../referee/empty.enc}:/lab/answers.enc:ro",
                                {"type": "volume", "source": "ng-x", "target": "/y", "volume": {"subpath": "s"}}]},
    }
    (tmp_path / "a.yml").write_text(yaml.safe_dump({"services": services, "volumes": {"ng-x": {}}}), encoding="utf-8")
    assert _sandbox_violations(tmp_path) == []


def test_base_images_are_pinned_by_digest():
    root = COMPOSE_DIR.parent
    dockerfiles = [root / "referee" / "Dockerfile", root / "seed" / "Dockerfile",
                   *sorted((root / "services").glob("*/Dockerfile"))]
    for path in dockerfiles:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.upper().startswith("FROM "):
                assert re.search(r"@sha256:[0-9a-f]{64}(\s|$)", line), f"{path}: {line}"
    for _, name, svc in _services():
        if "image" in svc and "build" not in svc:
            assert re.search(r"@sha256:[0-9a-f]{64}$", svc["image"]), name
