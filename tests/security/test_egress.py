"""The network gate: nothing leaves except allowed destinations."""

import socket
import threading

import httpx
import pytest

from shield.security import egress


@pytest.fixture
def gate(real_egress):
    egress.install("enforce", extra=[".example-allowed.org"])
    yield egress


def test_decisions_without_installing() -> None:
    d = egress.decide
    for local in ("localhost", "127.0.0.1", "::1", "192.168.1.20", "10.0.0.5",
                  "100.101.102.103", "macbook.local", "mac.tail1234.ts.net", "printer"):
        assert d(local).allowed and d(local).local, local
    assert d("api.open-meteo.com").destination == "weather"
    assert d("web.push.apple.com").destination == "notifications"
    assert d("wns2-by3p.notify.windows.com").allowed
    for remote in ("api.openai.com", "api.anthropic.com", "huggingface.co", "8.8.8.8",
                   "evil-open-meteo.com", "open-meteo.com.evil.net"):
        assert not d(remote).allowed, remote
    assert d("cdn.example-allowed.org", [".example-allowed.org"]).allowed


def test_blocks_lookup_and_logs(gate) -> None:
    with pytest.raises(socket.gaierror):
        socket.getaddrinfo("api.openai.com", 443)
    last = egress.read_log(1)[-1]
    assert last["host"] == "api.openai.com" and last["outcome"] == "blocked"


def test_blocks_public_ip_connect(gate) -> None:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(egress.EgressBlocked):
            s.connect(("8.8.8.8", 53))
    finally:
        s.close()


def test_httpx_request_is_refused_before_it_leaves(gate) -> None:
    with egress.purpose("test"):
        with pytest.raises(httpx.ConnectError):
            httpx.get("https://api.anthropic.com/v1/messages", trust_env=False, timeout=2)
    last = egress.read_log(1)[-1]
    assert last["purpose"] == "test" and last["outcome"] == "blocked"


def test_local_connections_still_work(gate) -> None:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    threading.Thread(target=lambda: server.accept()[0].close(), daemon=True).start()
    client = socket.create_connection(("localhost", port), timeout=2)
    client.close()
    server.close()
    assert not any(e["host"] in ("localhost", "127.0.0.1") for e in egress.read_log(50))


def test_allowed_destination_is_logged_with_its_address(gate, monkeypatch) -> None:
    fake = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("203.0.113.7", 443))]
    monkeypatch.setitem(egress._state, "real_getaddrinfo", lambda *a, **k: fake)
    with egress.purpose("weather: town or coordinates only"):
        socket.getaddrinfo("api.open-meteo.com", 443)
    last = egress.read_log(1)[-1]
    assert last["outcome"] == "sent" and last["destination"] == "weather"
    assert egress.decide("203.0.113.7").allowed  # its address may now be reached


def test_log_mode_records_without_blocking(real_egress, monkeypatch) -> None:
    egress.install("log")
    monkeypatch.setitem(egress._state, "real_getaddrinfo", lambda *a, **k: [])
    socket.getaddrinfo("api.openai.com", 443)
    assert egress.read_log(1)[-1]["outcome"] == "would block"


def test_one_way(real_egress) -> None:
    egress.install("enforce")
    egress.install("log")
    assert egress.mode() == "enforce"


def test_config_off_and_cli(real_egress, tmp_path, monkeypatch) -> None:
    from click.testing import CliRunner

    from shield.cli.egress_cmd import egress as group

    out = CliRunner().invoke(group, ["check", "https://api.openai.com/v1"]).output
    assert "blocked" in out and "egress_allow" in out
    out = CliRunner().invoke(group, ["status"]).output
    assert "api.open-meteo.com" in out and "Always allowed" in out
