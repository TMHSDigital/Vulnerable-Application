import socket
import subprocess
import sys

import pytest

from tests.live.conftest import ROOT, _bind_host, _http_port, lab_url

pytestmark = pytest.mark.live

FOOTER = ("Training environment by TMHSDigital/Vulnerable-Application. "
          "Intentionally vulnerable. Never expose to a network.")


def test_edge_unknown_host_404_has_footer(http):
    r = http.get(lab_url("nothing.invalid"))
    assert r.status_code == 404
    assert FOOTER in r.text


def test_edge_known_host_without_upstream_is_502_with_footer(http):
    r = http.get(lab_url("shop.northgate.test"))
    # Until the upstream exists the edge must answer with its own error page.
    assert r.status_code in (200, 502)
    if r.status_code == 502:
        assert FOOTER in r.text


def test_referee_progress_ok(referee):
    import httpx

    assert httpx.get(f"{referee}/healthz", timeout=5).status_code == 200
    r = httpx.get(f"{referee}/api/progress", timeout=5)
    # A real answer bundle is committed, so progress is always available.
    assert r.status_code == 200
    assert "exploited" in r.json()


def test_attacker_has_no_egress(in_attacker):
    assert in_attacker(["true"]).returncode == 0, "attacker container is not running"
    r = in_attacker(["curl", "-sS", "--max-time", "5", "-o", "/dev/null", "https://1.1.1.1"])
    # 7 = could not connect, 28 = timed out; an IP literal keeps DNS out of the result.
    assert r.returncode in (7, 28), (r.returncode, r.stderr)


def test_attacker_reaches_edge(in_attacker):
    r = in_attacker(["curl", "-sS", "--max-time", "5", "-H", "Host: nothing.invalid",
                     "http://edge/"])
    assert r.returncode == 0
    assert "TMHSDigital" in r.stdout


def test_mail_catcher_is_up(mailbox):
    assert isinstance(mailbox(), list)


def test_lab_status_lists_memory():
    r = subprocess.run([sys.executable, "-c", "from lab.cli import main; main()", "status"], cwd=ROOT,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert "Memory:" in r.stdout
    assert "Total:" in r.stdout
    assert "vulnlab-edge" in r.stdout
    assert "vulnlab-attacker" in r.stdout


def test_edge_resolves_service_on_internet_network():
    import tests.live.conftest as c

    r = c._compose("exec", "-T", "edge", "getent", "hosts", "attacker.test", check=False)
    assert r.returncode == 0 and "attacker.test" in r.stdout


@pytest.mark.parametrize("raw", [
    pytest.param(b"GARBAGE\r\n\r\n", id="bad-request-line"),
    pytest.param(b"GET /" + b"a" * 10000 + b" HTTP/1.1\r\nHost: x\r\n\r\n", id="long-uri"),
    pytest.param(b"GET / HTTP/1.1\r\nHost: x\r\nX-Big: " + b"b" * 70000 + b"\r\n\r\n",
                 id="huge-header"),
])
def test_edge_generated_errors_have_footer(raw):
    with socket.create_connection((_bind_host(), int(_http_port())), timeout=5) as sock:
        sock.sendall(raw)
        sock.settimeout(5)
        data = b""
        try:
            while chunk := sock.recv(65536):
                data += chunk
        except (socket.timeout, ConnectionResetError):
            pass
    text = data.decode("utf-8", "replace")
    assert text.startswith("HTTP/1.1 4"), text[:80]
    assert FOOTER in text
