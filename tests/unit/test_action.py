"""Structure of the composite Action, the published-images override and the CI workflows."""
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
IMAGE = "ghcr.io/tmhsdigital/vulnlab-{}:${{LAB_VERSION:-latest}}"
SHA_PIN = re.compile(r"^[\w.-]+/[\w.-]+(/[\w./-]+)?@[0-9a-f]{40}$")


def _load(path: Path) -> dict:
    # PyYAML reads the bare key `on` as True; normalise it back.
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if True in data:
        data["on"] = data.pop(True)
    return data


def _steps(doc: dict):
    if "runs" in doc:
        yield from doc["runs"]["steps"]
        return
    for job in doc["jobs"].values():
        yield from job.get("steps", [])


# --- action.yml ---

def test_action_inputs_and_outputs():
    action = _load(ROOT / "action.yml")
    inputs = action["inputs"]
    assert {k: str(inputs[k]["default"]) for k in ("mode", "version", "test-hooks", "attacker")} == {
        "mode": "web", "version": "latest", "test-hooks": "false", "attacker": "false"}
    assert {"http-port", "referee-url"} <= set(action["outputs"])
    for out in action["outputs"].values():
        assert out["value"].startswith("${{ steps.")
    assert action["runs"]["using"] == "composite"


def test_action_installs_the_lab_and_starts_it_through_lab():
    action = _load(ROOT / "action.yml")
    steps = list(_steps(action))
    assert any(str(s.get("uses", "")).startswith("actions/setup-python@") for s in steps)
    scripts = "\n".join(s.get("run", "") for s in steps)
    assert "pip install" in scripts and "GITHUB_ACTION_PATH" in scripts
    assert re.search(r"lab --yes up\b", scripts)
    assert "docker compose" not in scripts  # secrets are derived by `lab`, never raw compose


def test_action_version_reaches_lab_as_lab_version_and_mode_after_double_dash():
    action = _load(ROOT / "action.yml")
    up = next(s for s in action["runs"]["steps"] if s.get("id") == "up")
    assert up["env"]["LAB_VERSION"] == "${{ inputs.version }}"  # `latest` -> the CLI's own version
    assert "latest" in action["inputs"]["version"]["description"]
    assert '-- "${mode_args[@]}"' in up["run"]
    mode_rx = re.search(r"grep -Eq '([^']+)'", up["run"]).group(1)
    for ok in ("web", "target staff", "vuln NG-001"):
        assert re.fullmatch(mode_rx.strip("^$"), ok), ok
    for bad in ("--build", "--test-hooks web", "web --attacker", "web; id", "-x"):
        assert not re.fullmatch(mode_rx.strip("^$"), bad), bad


def test_action_never_interpolates_expressions_in_shell():
    for step in _steps(_load(ROOT / "action.yml")):
        assert "${{" not in step.get("run", ""), step.get("name")
        if "run" in step:
            assert step.get("shell") == "bash", step.get("name")


# --- compose/images.yml ---

def _built_services() -> set[str]:
    out = set()
    for path in sorted((ROOT / "compose").glob("*.y*ml")):
        if path.name == "images.yml":
            continue
        for name, svc in (_load(path).get("services") or {}).items():
            if "build" in (svc or {}):
                out.add(name)
    return out


def test_every_built_service_has_a_published_image():
    built = _built_services()
    assert {"referee", "edge", "attacker", "victims", "victims-ctl", "ns-seed"} <= built
    images = _load(ROOT / "compose" / "images.yml")["services"]
    assert set(images) == built
    for name in built:
        assert images[name]["image"] == IMAGE.format(name), name


def test_published_images_carry_oci_source_labels():
    images = _load(ROOT / "compose" / "images.yml")["services"]
    for name, svc in images.items():
        labels = svc["build"]["labels"]
        assert labels["org.opencontainers.image.source"] == "${LAB_IMAGE_SOURCE:-}", name
        assert labels["org.opencontainers.image.version"] == "${LAB_VERSION:-latest}", name
    # The release workflow supplies the repository URL (compose/ may not name the repository).
    env = _load(WORKFLOWS / "images.yml")["jobs"]["publish"]["env"]
    assert env["LAB_IMAGE_SOURCE"] == "https://github.com/TMHSDigital/Vulnerable-Application"


# --- workflows ---

@pytest.fixture(scope="module")
def ci():
    return _load(WORKFLOWS / "ci.yml")


@pytest.fixture(scope="module")
def images_wf():
    return _load(WORKFLOWS / "images.yml")


def _all_workflow_docs():
    return [_load(p) for p in sorted(WORKFLOWS.glob("*.yml"))] + [_load(ROOT / "action.yml")]


def _all_uses(doc: dict):
    for step in _steps(doc):
        if step.get("uses"):
            yield step["uses"]
    for job in (doc.get("jobs") or {}).values():
        if job.get("uses"):  # reusable workflow
            yield job["uses"]


def test_third_party_actions_are_pinned_to_a_commit():
    for doc in _all_workflow_docs():
        for uses in _all_uses(doc):
            if not uses.startswith("./"):
                assert SHA_PIN.match(uses), uses


def test_pin_check_also_sees_job_level_uses():
    doc = {"jobs": {"a": {"uses": "org/repo/.github/workflows/x.yml@main"}, "b": {"steps": []}}}
    assert list(_all_uses(doc)) == ["org/repo/.github/workflows/x.yml@main"]
    assert not SHA_PIN.match("org/repo/.github/workflows/x.yml@main")


def test_no_event_data_in_run_scripts():
    for doc in _all_workflow_docs():
        for step in _steps(doc):
            run = step.get("run", "")
            assert "github.event" not in run and "github.head_ref" not in run, step.get("name")
            assert "${{" not in run, step.get("name")


def test_ci_triggers_permissions_and_jobs(ci):
    assert set(ci["on"]) >= {"push", "pull_request"}
    assert "pull_request_target" not in ci["on"]
    assert ci["permissions"] == {"contents": "read"}
    assert set(ci["jobs"]) >= {"unit", "live"}
    for job in ci["jobs"].values():
        assert "permissions" not in job or job["permissions"] == {"contents": "read"}
    unit = "\n".join(s.get("run", "") for s in ci["jobs"]["unit"]["steps"])
    assert "pip install -e .[dev]" in unit or 'pip install -e ".[dev]"' in unit
    assert "pytest tests/unit" in unit and "scripts/pre-commit --all" in unit


def test_ci_cancels_only_superseded_pull_requests(ci):
    assert ci["concurrency"]["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"


def test_ci_live_job(ci):
    live = ci["jobs"]["live"]
    assert live["runs-on"] == "ubuntu-latest"
    assert live.get("timeout-minutes")
    runs = "\n".join(s.get("run", "") for s in live["steps"])
    assert "lab unlock" in runs and "scripts/verify-all.sh --build" in runs
    assert "check_versions" in runs  # Docker Engine / Compose floor, printed and enforced
    uploads = {s["with"]["name"]: s for s in live["steps"]
               if str(s.get("uses", "")).startswith("actions/upload-artifact@")}
    assert set(uploads) == {"live-results"}  # counts only: the exploit-suite detail is never uploaded
    upload = uploads["live-results"]
    assert upload.get("if") == "always()"
    assert "runtime/boot_seconds" in upload["with"]["path"]
    assert "lab-status" in upload["with"]["path"]
    assert "exploits" not in upload["with"]["path"]
    assert 1 <= int(upload["with"]["retention-days"]) <= 14
    assert "secrets." not in (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")


def test_verify_all_prints_only_counts_for_the_exploit_suite():
    script = (ROOT / "scripts" / "verify-all.sh").read_text(encoding="utf-8")
    runs = [line for line in script.splitlines() if "pytest" in line and "answers/exploits" in line
            and not line.lstrip().startswith(("#", "echo"))]
    assert len(runs) == 1
    # Every byte pytest prints goes to the detail file; the console gets the summary line only.
    assert re.search(r'>"\$detail" 2>&1\s*$', runs[0]) and "--junitxml" in runs[0]
    assert "-rA" in runs[0] and "-p no:cacheprovider" in runs[0]
    # Failures are summarised by position only (lab/exploit_summary.py needs the file attribute).
    assert "junit_family=xunit1" in runs[0]
    assert '"$PY" -m lab.exploit_summary "$xml" "$rc"' in script
    assert re.search(r"^step live .*pytest tests/live ", script, re.M)
    assert "answers/exploits" not in next(l for l in script.splitlines() if l.startswith("step live"))


def test_images_workflow_publishes_only_on_version_tags(images_wf):
    on = images_wf["on"]
    assert set(on) == {"push"}
    assert on["push"] == {"tags": ["v*"]}
    assert images_wf["permissions"] == {"contents": "read"}
    jobs = images_wf["jobs"]
    assert any(j.get("permissions") == {"contents": "read", "packages": "write"} for j in jobs.values())
    text = (WORKFLOWS / "images.yml").read_text(encoding="utf-8")
    assert "secrets.GITHUB_TOKEN" in text
    runs = "\n".join(st.get("run", "") for st in jobs["publish"]["steps"])
    assert "python -m lab.images" in runs and "GITHUB_ENV" in runs  # source-digest labels
    assert "source-digest labels OK" in runs
    # latest moves only for the highest release tag, so it can never go backwards.
    assert "--sort=-v:refname" in runs and 'v$LAB_VERSION' in runs
    checkout = jobs["publish"]["steps"][0]
    assert checkout["with"]["fetch-depth"] == 0
    env = jobs["publish"]["env"]
    assert env["COMPOSE_FILE"].split(":") == ["compose/base.yml", "compose/northgate.yml", "compose/images.yml"]
    assert set(env["COMPOSE_PROFILES"].split(",")) == {"northgate", "attacker"}
    assert env["COMPOSE_PROJECT_NAME"] == "vulnlab"
