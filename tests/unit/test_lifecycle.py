import json
import re
import subprocess

import pytest
from click.testing import CliRunner

from lab import docker, flags, hostsmap, lifecycle, referee_client
from lab.cli import main
from lab.errors import LabError


@pytest.fixture
def env(tmp_path, monkeypatch):
    for var in ("LAB_BIND", "LAB_HTTP_PORT", "LAB_REFEREE_PORT", "LAB_HOOKS_PORT", "LAB_TEST_HOOKS",
                "LAB_NONINTERACTIVE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(flags, "runtime_dir", lambda: tmp_path)
    monkeypatch.setattr(lifecycle, "runtime_dir", lambda: tmp_path)
    monkeypatch.setattr(lifecycle, "answers_enc_path", lambda: tmp_path / "answers.enc")
    monkeypatch.setattr(docker, "preflight", lambda: None)
    monkeypatch.setattr(docker, "check_versions", lambda: ("28.0.0", "2.38.0"))
    monkeypatch.delenv("LAB_VERSION", raising=False)
    monkeypatch.setattr(lifecycle, "check_ports_free", lambda ports, **kw: calls.setdefault("ports", ports))
    calls.clear()
    calls["compose"] = []
    calls["reload"] = []
    monkeypatch.setattr(referee_client, "reload_best_effort", lambda url: calls["reload"].append(url))

    def fake_compose(args, env=None, check=True, capture=False, echo=True):
        calls["compose"].append((list(args), dict(env or {})))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(docker, "compose", fake_compose)
    # No registry in unit tests: by default every published image is present and matches this checkout.
    calls["pull"] = []
    calls["plan_result"] = ([], "")

    def fake_plan(argv, env, services):
        calls["pull"].append((list(argv), dict(env), services))
        return calls["plan_result"]

    monkeypatch.setattr(lifecycle, "_plan_published_images", fake_plan)
    monkeypatch.setattr(lifecycle.images, "digest_env", lambda: {"LAB_DIGEST_SHOP": "d" * 64})
    # No foreign containers attached, and the first-run warning already acknowledged, unless a test says so.
    calls["attached"] = {}
    monkeypatch.setattr(lifecycle, "attached_containers", lambda: calls["attached"])
    (tmp_path / lifecycle.FIRST_RUN_FILE).write_text('{"first_run_warning": "earlier"}', encoding="utf-8")
    return tmp_path


calls: dict = {}


def run(*args):
    return CliRunner().invoke(main, list(args))


def test_up_argv_and_state(env):
    result = run("up", "web")
    assert result.exit_code == 0, result.output
    argv, cenv = calls["compose"][-1]
    assert argv[:6] == ["--project-name", "vulnlab", "-f", "compose/base.yml", "-f", "compose/northgate.yml"]
    assert "--profile" in argv and "northgate" in argv
    assert argv[argv.index("up"):] == ["up", "-d", "--wait", "--no-build"]
    assert cenv["LAB_BIND"] == "127.0.0.1" and cenv["LAB_HTTP_PORT"] == "80"
    assert cenv["LAB_TEST_HOOKS"] == "0"
    state = flags.load_state()
    assert state.mode == "web" and state.placement == "host" and state.seed
    assert calls["ports"] == [80, 8099]


def test_up_target_lists_services_and_hooks(env):
    result = run("up", "target", "staff", "--test-hooks", "--attacker")
    assert result.exit_code == 0, result.output
    argv, cenv = calls["compose"][-1]
    assert argv.count("--profile") == 2 and "attacker" in argv
    tail = argv[argv.index("up"):]
    assert "staff" in tail and "referee" in tail
    assert cenv["LAB_TEST_HOOKS"] == "1"
    assert calls["ports"] == [80, 8099, 8098]


def test_seed_reused_then_rotated(env):
    run("up", "web")
    seed1 = flags.load_state().seed
    run("up", "web")
    assert flags.load_state().seed == seed1
    run("up", "full")
    assert flags.load_state().seed != seed1


def test_up_without_answer_key_skips_flags(env):
    result = run("up", "web")
    assert "skipping flag generation" in result.output
    assert list((env / "flags").glob("*.json")) == []


def test_vuln_without_key_fails(env):
    result = run("up", "vuln", "EX-001")
    assert result.exit_code == 2 and "Traceback" not in result.output


def test_personas_env_always_written(env, monkeypatch):
    monkeypatch.setattr(lifecycle, "persona_names", lambda: [])
    monkeypatch.setattr(lifecycle, "load_personas", lambda: None)
    result = run("up", "web")
    assert (env / "personas.env").read_text() == ""
    assert "no personas defined" in result.output
    monkeypatch.setattr(lifecycle, "load_personas", lambda: {"A_USER": "x", "B": "y"})
    run("up", "web")
    assert (env / "personas.env").read_text() == "A_USER=x\nB=y\n"


def test_expose_lan_refused_headless(env):
    result = run("--yes", "up", "web", "--expose-lan")
    assert result.exit_code == 2
    assert "--expose-lan needs an interactive confirmation" in result.output
    assert calls["compose"] == []


PHRASE = "expose the lab\n"


def test_expose_lan_confirmed(env):
    result = CliRunner().invoke(main, ["up", "web", "--expose-lan"], input=PHRASE)
    assert result.exit_code == 0, result.output
    assert 'Type "expose the lab"' in result.output
    assert calls["compose"][-1][1]["LAB_BIND"] == "0.0.0.0"


@pytest.mark.parametrize("typed", ["n\n", "y\n", "yes\n", "Expose the lab\n", "expose\n", "\n", ""])
def test_expose_lan_needs_the_exact_phrase(env, typed):
    result = CliRunner().invoke(main, ["up", "web", "--expose-lan"], input=typed)
    assert result.exit_code != 0 and calls["compose"] == [] and calls["pull"] == []
    assert flags.load_state() is None


def test_first_run_warning_is_shown_once(env):
    (env / lifecycle.FIRST_RUN_FILE).unlink()
    first = CliRunner().invoke(main, ["up", "web"], input="y\n")
    assert first.exit_code == 0, first.output
    assert "intentionally vulnerable" in first.output and "Continue?" in first.output
    assert lifecycle.first_run_seen()
    second = run("up", "web")
    assert second.exit_code == 0 and "intentionally vulnerable" not in second.output


def test_first_run_warning_declined_starts_nothing(env):
    (env / lifecycle.FIRST_RUN_FILE).unlink()
    result = CliRunner().invoke(main, ["up", "web"], input="n\n")
    assert result.exit_code != 0 and calls["compose"] == []
    assert not lifecycle.first_run_seen()


@pytest.mark.parametrize("how", [["--yes"], []])
def test_first_run_warning_headless_prints_without_a_prompt(env, monkeypatch, how):
    (env / lifecycle.FIRST_RUN_FILE).unlink()
    if not how:
        monkeypatch.setenv("LAB_NONINTERACTIVE", "1")
    result = CliRunner().invoke(main, [*how, "up", "web"])
    assert result.exit_code == 0, result.output
    assert "intentionally vulnerable" in result.output and "Continue?" not in result.output
    assert lifecycle.first_run_seen()


def test_first_run_record_survives_a_corrupt_file(env):
    (env / lifecycle.FIRST_RUN_FILE).write_text("not json", encoding="utf-8")
    assert not lifecycle.first_run_seen()
    lifecycle.record_first_run()
    assert lifecycle.first_run_seen()


def test_stale_placement_resets_to_host_on_up_and_reset(env, monkeypatch):
    run("up", "web")
    state = flags.load_state()
    state.placement = "internal"
    flags.save_state(state)
    assert run("up", "web").exit_code == 0
    assert flags.load_state().placement == "host"
    state = flags.load_state()
    state.placement = "attached"
    flags.save_state(state)
    assert run("reset").exit_code == 0
    assert flags.load_state().placement == "host"


@pytest.mark.parametrize("attached, expected", [({"internet": ["kali"]}, "attached"),
                                                ({"northgate-internal": ["kali"]}, "internal"),
                                                ({"internet": ["a"], "northgate-internal": ["b"]}, "internal")])
def test_placement_kept_while_a_container_is_attached(env, attached, expected):
    calls["attached"] = attached
    assert run("up", "web").exit_code == 0
    assert flags.load_state().placement == expected
    assert run("reset").exit_code == 0
    assert flags.load_state().placement == expected


def test_placement_option_wins(env):
    calls["attached"] = {"northgate-internal": ["kali"]}
    assert run("up", "web", "--placement", "attacker").exit_code == 0
    assert flags.load_state().placement == "attacker"
    assert run("reset", "--placement", "host").exit_code == 0
    assert flags.load_state().placement == "host"


def test_attached_containers_ignores_lab_containers(monkeypatch):
    outputs = {"vulnlab_internet": "vulnlab-edge-1\nkali\n", "vulnlab_northgate-internal": ""}

    def fake(args, check=True, capture=False, echo=True):
        assert echo is False and check is False   # a missing network is normal, never an error
        return subprocess.CompletedProcess(args, 0 if args[2] in outputs else 1, outputs.get(args[2], ""), "")

    monkeypatch.setattr(docker, "run_docker", fake)
    assert lifecycle.attached_containers() == {"internet": ["kali"]}
    outputs.clear()
    assert lifecycle.attached_containers() == {}


def test_loopback_bind_is_allowed(env, monkeypatch):
    for addr in ("127.0.0.1", "127.0.0.2", "::1", "localhost"):
        monkeypatch.setenv("LAB_BIND", addr)
        result = run("--yes", "up", "web")
        assert result.exit_code == 0, result.output
        assert calls["compose"][-1][1]["LAB_BIND"] == addr


@pytest.mark.parametrize("headless", [True, False])
def test_non_loopback_bind_needs_expose_lan(env, monkeypatch, headless):
    monkeypatch.setenv("LAB_BIND", "0.0.0.0")
    result = CliRunner().invoke(main, ["--yes", "up", "web"] if headless else ["up", "web"], input=PHRASE)
    assert result.exit_code == 2
    assert "not a loopback address" in result.output and "--expose-lan" in result.output
    assert calls["compose"] == [] and calls["pull"] == []


def test_non_loopback_bind_refused_headless_even_with_expose_lan(env, monkeypatch):
    monkeypatch.setenv("LAB_BIND", "192.168.1.20")
    result = run("--yes", "up", "web", "--expose-lan")
    assert result.exit_code == 2 and calls["compose"] == []


def test_non_loopback_bind_with_expose_lan_confirmed(env, monkeypatch):
    monkeypatch.setenv("LAB_BIND", "192.168.1.20")
    result = CliRunner().invoke(main, ["up", "web", "--expose-lan"], input=PHRASE)
    assert result.exit_code == 0, result.output
    assert "192.168.1.20" in result.output
    assert calls["compose"][-1][1]["LAB_BIND"] == "192.168.1.20"


def test_reset_refuses_a_non_loopback_bind(env, monkeypatch):
    run("up", "web")
    calls["compose"].clear()
    monkeypatch.setenv("LAB_BIND", "0.0.0.0")
    result = run("--yes", "reset")
    assert result.exit_code == 2 and "not a loopback address" in result.output
    assert calls["compose"] == []  # refused before the volumes are wiped


def test_target_with_attacker_names_the_attacker(env):
    assert run("up", "target", "staff", "--attacker").exit_code == 0
    argv, _ = calls["compose"][-1]
    assert "attacker" in argv[argv.index("up"):]
    assert run("up", "target", "staff").exit_code == 0
    argv, _ = calls["compose"][-1]
    assert "attacker" not in argv[argv.index("up"):]


def test_down_keeps_volumes(env):
    assert run("down").exit_code == 0
    argv = calls["compose"][-1][0]
    assert argv[-2:] == ["down", "--remove-orphans"] and "-v" not in argv


def test_down_and_status_include_attacker_profile(env, monkeypatch):
    monkeypatch.setattr(docker, "run_docker", lambda args, check=True, capture=False: subprocess.CompletedProcess(args, 0, "", ""))
    assert run("down").exit_code == 0
    down_argv = calls["compose"][-1][0]
    assert "attacker" in [down_argv[i + 1] for i, a in enumerate(down_argv) if a == "--profile"]
    run("status")
    status_argv = calls["compose"][-1][0]
    assert "attacker" in [status_argv[i + 1] for i, a in enumerate(status_argv) if a == "--profile"]


def test_reset_new_seed_same_mode(env):
    run("up", "full")
    seed1 = flags.load_state().seed
    result = run("reset")
    assert result.exit_code == 0, result.output
    verbs = [a[a.index("down") if "down" in a else a.index("up")] for a, _ in calls["compose"]]
    assert verbs[-2:] == ["down", "up"]
    down_argv = calls["compose"][-2][0]
    assert "-v" in down_argv
    state = flags.load_state()
    assert state.mode == "full" and state.seed != seed1


def test_reset_with_hooks_and_attacker(env):
    run("up", "web")
    result = run("reset", "--test-hooks", "--attacker")
    assert result.exit_code == 0, result.output
    argv, cenv = calls["compose"][-1]
    assert "compose/hooks.yml" in argv and cenv["LAB_TEST_HOOKS"] == "1"
    assert "attacker" in [argv[i + 1] for i, a in enumerate(argv) if a == "--profile"]
    assert "-v" in calls["compose"][-2][0]


def test_reset_without_state(env):
    result = run("reset")
    assert result.exit_code == 2 and "nothing to reset" in result.output


def test_attach_records_placement(env, monkeypatch):
    run("up", "web")
    calls["docker"] = []

    def fake_docker(args, check=True, capture=False):
        calls["docker"].append(list(args))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(docker, "run_docker", fake_docker)
    assert run("attach", "kali").exit_code == 0
    assert calls["docker"][-1] == ["network", "connect", "vulnlab_internet", "kali"]
    assert flags.load_state().placement == "attached"
    assert run("attach", "kali", "--network", "northgate-internal").exit_code == 0
    assert calls["docker"][-1] == ["network", "connect", "vulnlab_northgate-internal", "kali"]
    assert flags.load_state().placement == "internal"


def test_status_memory_total(env, monkeypatch):
    def fake_docker(args, check=True, capture=False):
        out = "vulnlab-shop-1 120MiB / 1GiB\nvulnlab-db-1 1GiB / 2GiB\nother 5GiB / 8GiB\n"
        return subprocess.CompletedProcess(args, 0, out, "")

    monkeypatch.setattr(docker, "run_docker", fake_docker)
    result = run("status")
    assert result.exit_code == 0, result.output
    assert calls["compose"][-1][0][-1] == "ps"
    assert "vulnlab-shop-1" in result.output and "other" not in result.output
    assert "Total: 1.12GiB" in result.output


def test_hosts_prints_lines(env):
    result = run("hosts")
    assert result.exit_code == 0
    assert "127.0.0.1 shop.northgate.test staff.northgate.test" in result.output


def test_hosts_write_headless_refused(env):
    result = run("--yes", "hosts", "--write")
    assert result.exit_code == 2 and "interactive" in result.output


def test_hosts_write_idempotent(tmp_path, monkeypatch):
    target = tmp_path / "hosts"
    target.write_text("127.0.0.1 localhost\n", encoding="utf-8")
    monkeypatch.setattr(hostsmap, "hosts_file", lambda: target)
    assert hostsmap.write_hosts() is True
    assert hostsmap.write_hosts() is False
    text = target.read_text(encoding="utf-8")
    assert text.count("shop.northgate.test") == 1 and text.startswith("127.0.0.1 localhost\n")


def test_hosts_write_permission_error(tmp_path, monkeypatch):
    target = tmp_path / "hosts"
    monkeypatch.setattr(hostsmap, "hosts_file", lambda: target)

    def deny(*a, **k):
        raise PermissionError("denied")

    monkeypatch.setattr(hostsmap, "_append", deny)
    with pytest.raises(LabError, match="administrator|sudo"):
        hostsmap.write_hosts()


def test_up_reloads_referee_after_compose(env, monkeypatch):
    monkeypatch.setenv("LAB_REFEREE_PORT", "9123")
    run("up", "web")
    assert calls["reload"] == ["http://127.0.0.1:9123"]


def test_reset_reloads_referee(env):
    run("up", "full")
    calls["reload"].clear()
    run("reset")
    assert calls["reload"] == ["http://127.0.0.1:8099"]


def test_bundle_path_env_falls_back_to_placeholder(env, monkeypatch):
    run("up", "web")
    assert calls["compose"][-1][1]["LAB_BUNDLE_PATH"] == "../referee/empty.enc"
    (env / "answers.enc").write_bytes(b"x")
    monkeypatch.setattr(lifecycle, "_load_key", lambda mode: None)
    run("up", "web")
    assert calls["compose"][-1][1]["LAB_BUNDLE_PATH"] == "../answers.enc"


def test_up_creates_flags_dir_before_compose(env, monkeypatch):
    assert not (env / "flags").exists()
    seen = []

    def check(args, env=None, check=True):
        seen.append((env_dir / "flags").is_dir())
        return subprocess.CompletedProcess(args, 0, "", "")

    env_dir = env
    monkeypatch.setattr(docker, "compose", check)
    assert run("up", "web").exit_code == 0
    assert seen == [True]


def test_load_personas_flattens_nested_mapping(monkeypatch):
    import sys
    import types

    mod = types.ModuleType("seed.northgate")
    mod.PERSONAS = {"staff": {"username": "u", "password": "p"}, "inbox": {"email": "e@x.test"}}
    pkg = types.ModuleType("seed")
    pkg.__path__ = []
    monkeypatch.setitem(sys.modules, "seed", pkg)
    monkeypatch.setitem(sys.modules, "seed.northgate", mod)
    monkeypatch.setattr("importlib.util.find_spec", lambda name: object())
    assert lifecycle.load_personas() == {
        "PERSONA_STAFF_USERNAME": "u", "PERSONA_STAFF_PASSWORD": "p", "PERSONA_INBOX_EMAIL": "e@x.test"}


def test_up_passes_a_per_seed_database_admin_password(env):
    run("up", "web")
    first = calls["compose"][-1][1]["NS_DB_ADMIN_PASSWORD"]
    assert len(first) == 32
    run("up", "web")
    assert calls["compose"][-1][1]["NS_DB_ADMIN_PASSWORD"] == first
    run("up", "full")
    assert calls["compose"][-1][1]["NS_DB_ADMIN_PASSWORD"] != first


def test_up_passes_per_seed_role_passwords(env):
    run("up", "web")
    passed = calls["compose"][-1][1]
    keys = {f"NS_DB_{role.upper()}_PASSWORD" for role in lifecycle.DB_ROLES}
    assert keys <= set(passed)
    values = [passed[k] for k in sorted(keys)] + [passed["NS_DB_ADMIN_PASSWORD"]]
    assert all(re.fullmatch(r"[0-9a-f]{32}", v) for v in values)
    assert len(set(values)) == len(values)
    assert {"ns_app", "ns_catalog", "ns_staff", "ns_rota", "ns_owner", "ns_inventory", "ns_stock", "ns_reports",
            "lab_referee"} <= set(lifecycle.DB_ROLES)
    run("up", "full")
    assert all(calls["compose"][-1][1][k] != passed[k] for k in keys)


def test_db_password_matches_the_documented_derivation():
    import hashlib
    assert lifecycle.db_password("ns_stock", "s33d") == hashlib.sha256(b"db-ns_stock:s33d").hexdigest()[:32]
    assert lifecycle.db_env("s33d")["NS_DB_ADMIN_PASSWORD"] == hashlib.sha256(b"db-admin:s33d").hexdigest()[:32]


def test_up_passes_per_seed_service_secrets(env):
    run("up", "web")
    passed = calls["compose"][-1][1]
    assert re.fullmatch(r"[0-9a-f]{12}", passed["LAB_REPORTS_API_KEY"])
    assert re.fullmatch(r"[0-9a-f]{32}", passed["LAB_REPORTS_SHARE_KEY"])
    run("up", "web")
    assert calls["compose"][-1][1]["LAB_REPORTS_API_KEY"] == passed["LAB_REPORTS_API_KEY"]
    run("up", "full")
    rotated = calls["compose"][-1][1]
    assert rotated["LAB_REPORTS_API_KEY"] != passed["LAB_REPORTS_API_KEY"]
    assert rotated["LAB_REPORTS_SHARE_KEY"] != passed["LAB_REPORTS_SHARE_KEY"]


def test_up_passes_per_seed_api_tokens_and_seed_secret(env):
    from seed import northgate

    run("up", "web")
    passed = calls["compose"][-1][1]
    tokens = dict(item.split(":") for item in passed["NS_API_TOKENS"].split(","))
    assert list(tokens) == list(northgate.API_TOKEN_HOLDERS)
    seed = flags.load_state().seed
    assert tokens["dana"] == lifecycle.api_token("dana", seed)
    assert all(re.fullmatch(r"\d{9}", t) for t in tokens.values())
    assert passed["NS_SEED_SECRET"] == lifecycle.seed_secret(seed)
    run("up", "full")
    rotated = calls["compose"][-1][1]
    assert rotated["NS_API_TOKENS"] != passed["NS_API_TOKENS"]
    assert rotated["NS_SEED_SECRET"] != passed["NS_SEED_SECRET"]


def test_service_secrets_match_the_documented_derivation():
    import hashlib
    env = lifecycle.service_env("s33d")
    assert env["LAB_REPORTS_API_KEY"] == hashlib.sha256(b"reports-api-key:s33d").hexdigest()[:12]
    assert env["LAB_REPORTS_SHARE_KEY"] == hashlib.sha256(b"reports-share-key:s33d").hexdigest()[:32]


def test_hooks_file_added_only_with_test_hooks(env):
    run("up", "web")
    assert "compose/hooks.yml" not in calls["compose"][-1][0]
    run("down")
    result = run("up", "web", "--test-hooks")
    assert result.exit_code == 0, result.output
    argv = calls["compose"][-1][0]
    assert argv[:10][-4:] == ["-f", "compose/images.yml", "-f", "compose/hooks.yml"]


def test_helper_env_carries_only_the_owner_address(env, monkeypatch):
    monkeypatch.setattr(lifecycle, "load_personas", lambda: {
        "PERSONA_INBOX_EMAIL": "o@x.test", "PERSONA_INBOX_PASSWORD": "secret"})
    run("up", "web")
    cenv = calls["compose"][-1][1]
    assert cenv["PERSONA_INBOX_EMAIL"] == "o@x.test"
    assert "secret" not in cenv.values()


def test_up_passes_per_seed_persona_passwords(env, monkeypatch):
    monkeypatch.setattr(lifecycle, "persona_names", lambda: ["inbox", "owner", "staff"])
    monkeypatch.setattr(lifecycle, "load_personas", lambda: {"PERSONA_STAFF_USERNAME": "dana"})
    run("up", "web")
    seed = flags.load_state().seed
    cenv = calls["compose"][-1][1]
    for name in ("inbox", "owner", "staff"):
        assert cenv[f"NS_PERSONA_{name.upper()}_PASSWORD"] == lifecycle.persona_password(name, seed)
    written = (env / "personas.env").read_text(encoding="utf-8")
    assert f"PERSONA_OWNER_PASSWORD={lifecycle.persona_password('owner', seed)}" in written
    assert "PERSONA_STAFF_USERNAME=dana" in written
    run("up", "full")
    assert calls["compose"][-1][1]["NS_PERSONA_OWNER_PASSWORD"] != cenv["NS_PERSONA_OWNER_PASSWORD"]


def test_up_passes_a_per_seed_console_marker(env):
    run("up", "web")
    cenv = calls["compose"][-1][1]
    assert re.fullmatch(r"[0-9a-f]{24}", cenv["LAB_CONSOLE_TAG"])
    assert cenv["LAB_CONSOLE_TAG"] != cenv["LAB_DESK_TAG"]
    run("up", "full")
    assert calls["compose"][-1][1]["LAB_CONSOLE_TAG"] != cenv["LAB_CONSOLE_TAG"]


# --- published images (pull by default, checked against this checkout, local build otherwise) ---

def _files(argv):
    return [argv[i + 1] for i, a in enumerate(argv) if a == "-f"]


def test_up_uses_matching_published_images_without_building(env):
    result = run("up", "web", "--test-hooks")
    assert result.exit_code == 0, result.output
    assert "building locally" not in result.output
    assert len(calls["pull"]) == 1
    assert len(calls["compose"]) == 1 and "build" not in calls["compose"][0][0]  # no build step
    argv, cenv = calls["compose"][-1]
    assert _files(argv) == ["compose/base.yml", "compose/northgate.yml", "compose/images.yml", "compose/hooks.yml"]
    assert argv[argv.index("up"):] == ["up", "-d", "--wait", "--no-build"]
    assert cenv["LAB_VERSION"] == lifecycle.__version__ and cenv["LAB_DIGEST_SHOP"] == "d" * 64


def test_up_builds_only_the_services_that_do_not_match(env):
    note = "note: building locally: shop (source differs from the 0.1.0 images)"
    calls["plan_result"] = (["shop", "staff"], note)
    result = run("up", "web")
    assert result.exit_code == 0, result.output
    assert [ln for ln in result.output.splitlines() if "building locally" in ln] == [note]
    (build_argv, build_env), (up_argv, _) = calls["compose"][-2:]
    assert build_argv[build_argv.index("build"):] == ["build", "shop", "staff"]
    assert "compose/images.yml" in _files(build_argv) and build_env["LAB_DIGEST_SHOP"] == "d" * 64
    assert up_argv[up_argv.index("up"):] == ["up", "-d", "--wait", "--no-build"]


def test_up_with_build_skips_the_pull(env):
    result = run("up", "web", "--build")
    assert result.exit_code == 0, result.output
    assert calls["pull"] == []
    argv, _ = calls["compose"][-1]
    assert "compose/images.yml" not in argv
    assert argv[argv.index("up"):] == ["up", "-d", "--wait", "--build"]


@pytest.mark.parametrize("value,expected", [(None, "current"), ("", "current"), ("latest", "current"),
                                            ("9.9.9", "9.9.9")])
def test_lab_version_selects_the_image_tag_and_latest_means_this_checkout(env, monkeypatch, value, expected):
    if value is not None:
        monkeypatch.setenv("LAB_VERSION", value)
    assert run("up", "web").exit_code == 0
    want = lifecycle.__version__ if expected == "current" else expected
    assert calls["pull"][0][1]["LAB_VERSION"] == want
    assert calls["compose"][-1][1]["LAB_VERSION"] == want


def test_reset_build_flag(env):
    run("up", "web", "--build")
    result = run("reset", "--build", "--test-hooks", "--attacker")
    assert result.exit_code == 0, result.output
    assert calls["pull"] == []
    argv, _ = calls["compose"][-1]
    assert "--build" in argv and "compose/hooks.yml" in argv
    result = run("reset", "--test-hooks", "--attacker")
    assert result.exit_code == 0, result.output
    assert len(calls["pull"]) == 1 and "compose/hooks.yml" in calls["pull"][0][0]


def test_target_mode_checks_only_its_services(env):
    assert run("up", "target", "staff").exit_code == 0
    services = calls["pull"][0][2]
    assert "staff" in services and "referee" in services


def test_up_refuses_old_docker_before_touching_compose(env, monkeypatch):
    def too_old():
        raise LabError("Docker Engine 25.0.3 is too old; the lab needs Docker Engine 26.0 or newer.")

    monkeypatch.setattr(docker, "check_versions", too_old)
    result = run("up", "web")
    assert result.exit_code == 2 and "too old" in result.output
    assert calls["compose"] == [] and calls["pull"] == []


def test_up_accepts_mode_words_after_double_dash(env):
    # The composite action runs `lab --yes up [flags] -- <mode words>`.
    result = run("up", "--test-hooks", "--attacker", "--", "target", "staff")
    assert result.exit_code == 0, result.output
    assert flags.load_state().mode == "target" and calls["ports"] == [80, 8099, 8098]
    assert run("up", "--", "--build").exit_code != 0


def test_up_sets_every_variable_the_seeder_reads(env):
    import yaml

    run("up", "web")
    passed = calls["compose"][-1][1]
    seeder = yaml.safe_load((lifecycle.repo_root() / "compose" / "northgate.yml").read_text(encoding="utf-8"))
    wanted = set()
    for value in seeder["services"]["ns-seed"]["environment"].values():
        wanted |= set(re.findall(r"\$\{([A-Z0-9_]+)", str(value)))
    assert wanted - set(passed) == set()
    assert passed["NS_API_TOKENS"] and passed["NS_SEED_SECRET"]
