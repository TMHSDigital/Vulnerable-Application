"""Simulated people. Hook-driven tests need `lab up web --test-hooks`."""
import json
import subprocess
import uuid

import pytest

from tests.live.conftest import _compose

pytestmark = pytest.mark.live

PERSONAS = ["staff", "owner", "inbox"]
PUBLIC_IPS = ["1.1.1.1:80", "8.8.8.8:53"]


@pytest.fixture(scope="module")
def hooks(run_persona):
    try:
        up = run_persona("nobody").status_code == 404
    except Exception:
        up = False
    if not up:
        pytest.skip("victims hook not reachable (start with: lab up web --test-hooks)")
    return run_persona


def _inspect(container: str) -> dict:
    cid = _compose("ps", "-q", container).stdout.strip()
    out = subprocess.run(["docker", "inspect", cid, "--format", "{{json .NetworkSettings.Networks}}"],
                         capture_output=True, text=True, check=True).stdout
    return {name.split("_", 1)[1]: v for name, v in json.loads(out).items()}


def _in_victims(*args) -> dict:
    out = _compose("exec", "-T", "victims", "python", "netcheck.py", *args).stdout
    return json.loads(out.strip().splitlines()[-1])


def _mgmt_ip(container: str) -> str:
    return _inspect(container)["mgmt"]["IPAddress"]


def _owner_has_mail():
    """The mail reader needs something to read: a password reset for the owner's shop account."""
    import httpx

    from seed.northgate import PERSONAS as ACCOUNTS
    from tests.live.conftest import _LabTransport, lab_url

    with httpx.Client(transport=_LabTransport(), timeout=20) as c:
        r = c.post(lab_url("shop.northgate.test", "/reset"), data={"email": ACCOUNTS["inbox"]["email"]})
        assert r.status_code == 200, r.status_code


@pytest.mark.parametrize("name", PERSONAS)
def test_each_persona_runs_clean(hooks, name):
    if name == "inbox":
        _owner_has_mail()
    body = hooks(name).json()
    assert body["errors"] == []
    assert len(body["visited"]) >= 1


def test_unknown_persona_is_404(hooks):
    assert hooks("nobody").status_code == 404


def test_a_failing_cycle_is_reported_not_fatal(hooks):
    # A cycle reports what it did; the service keeps answering.
    body = hooks("staff").json()
    assert set(body) == {"visited", "errors"}
    assert hooks("staff").status_code == 200


def test_browser_container_networks():
    assert set(_inspect("victims")) == {"internet", "victims-link"}


def test_helper_has_control_only_with_hooks(hooks):
    assert set(_inspect("victims-ctl")) == {"mgmt", "victims-link", "control"}


def test_browser_container_has_no_route_to_management_or_internet():
    targets = {"ns-mail:8025": "ns-mail", "referee:8000": "referee", "ns-db:5432": "ns-db"}
    checks = list(targets) + [f"{_mgmt_ip(c)}:{p}" for c, p in (("ns-mail", 8025), ("referee", 8000), ("ns-db", 5432))]
    checks.append(f"{_inspect('referee')['control']['IPAddress']}:8000")   # referee's control address
    control = "shop.northgate.test:80"                                    # must connect: proves the probe works
    result = _in_victims("tcp", control, *checks, *PUBLIC_IPS)
    assert result.pop(control) is True, "positive control failed: the probe itself is broken"
    assert set(result) == set(checks) | set(PUBLIC_IPS)
    assert not any(result.values()), result


def test_browser_page_cannot_load_the_mail_api():
    ip = _mgmt_ip("ns-mail")
    urls = ["http://ns-mail:8025/api/v1/messages", f"http://{ip}:8025/api/v1/messages",
            "http://shop.northgate.test/"]
    result = _in_victims("browse", *urls)
    assert result[urls[0]]["ok"] is False and result[urls[1]]["ok"] is False, result
    assert result[urls[2]]["ok"] is True, result    # the public side still works in the same context


def test_mail_to_the_owner_is_read_and_its_link_opened(hooks):
    link = f"http://shop.northgate.test/account/check-{uuid.uuid4().hex[:8]}"
    send = ("import smtplib;from email.message import EmailMessage as E;m=E();"
            "m['To']='owner@northgate.test';m['From']='shop@northgate.test';m['Subject']='Account notice';"
            f"m.set_content('Open {link} to continue');smtplib.SMTP('ns-mail',1025).send_message(m)")
    _compose("exec", "-T", "victims-ctl", "python", "-c", send)
    body = hooks("inbox").json()
    assert link in body["visited"], body
    # Handled once: the message is gone and a second pass finds nothing.
    assert hooks("inbox").json()["visited"] == []
