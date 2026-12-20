import socket

import pytest

from lab.errors import LabError
from lab.modes import check_ports_free, required_ports


def test_port_in_use(monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        monkeypatch.setenv("LAB_BIND", "127.0.0.1")
        monkeypatch.setenv("LAB_HTTP_PORT", str(port))
        monkeypatch.delenv("LAB_REFEREE_PORT", raising=False)
        with pytest.raises(LabError) as exc:
            check_ports_free(required_ports(False))
    assert "LAB_HTTP_PORT" in exc.value.message and str(port) in exc.value.message


def test_free_ports_pass(monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    monkeypatch.setenv("LAB_BIND", "127.0.0.1")
    monkeypatch.setenv("LAB_HTTP_PORT", str(port))
    check_ports_free([port])


def test_required_ports_defaults(monkeypatch):
    for var in ("LAB_HTTP_PORT", "LAB_REFEREE_PORT", "LAB_HOOKS_PORT"):
        monkeypatch.delenv(var, raising=False)
    assert required_ports(False) == [80, 8099]
    assert required_ports(True) == [80, 8099, 8098]


def _fake_socket(err):
    class Fake:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def bind(self, addr):
            raise OSError(err, "simulated")

    return Fake


def test_eacces_is_not_in_use(monkeypatch):
    import errno
    from lab import modes
    monkeypatch.setattr(modes.socket, "socket", _fake_socket(errno.EACCES))
    check_ports_free([80])


@pytest.mark.parametrize("code", [98, 10048])
def test_addr_in_use_errnos(monkeypatch, code):
    import errno
    from lab import modes
    monkeypatch.setattr(modes, "_IN_USE", {errno.EADDRINUSE, 10048})
    monkeypatch.setattr(modes.socket, "socket", _fake_socket(code))
    monkeypatch.delenv("LAB_HTTP_PORT", raising=False)
    if code not in modes._IN_USE:
        pytest.skip("errno 98 is not EADDRINUSE on this platform")
    with pytest.raises(LabError, match="LAB_HTTP_PORT"):
        check_ports_free([80])
