# ruff: noqa: E501
"""Phase 7: model benchmark, autostart LaunchAgents and the server's wait."""

from __future__ import annotations

import json
import plistlib
from datetime import date

from shield.cli import autostart_cmd, bench_personal
from shield.cli.remote_cmd import build_server_plist

TODAY = date(2026, 12, 2)


class _Engine:
    """Answers like a decent model, or a sloppy one."""

    def __init__(self, good: bool):
        self.good = good

    def generate(self, messages, **kwargs):
        question = messages[-1].content
        usage = {"completion_tokens": 20}
        if question == "Say OK.":
            return {"content": "OK"}
        if "17 times 23" in question:
            return {"content": "391" if self.good else "about 400", "usage": usage}
        if "calendar tomorrow" in question:
            date_ = "2026-12-03" if self.good else "2026-12-02"
            return {
                "content": "",
                "tool_calls": [
                    {
                        "name": "get_calendar_events",
                        "arguments": json.dumps({"start_date": date_}),
                    }
                ],
                "usage": usage,
            }
        if "autumn" in question:
            if self.good:
                return {"content": "Leaves fall.", "usage": usage}
            return {
                "content": "",
                "tool_calls": [{"name": "get_calendar_events", "arguments": "{}"}],
            }
        return {
            "content": "Your policy renews January 3, 2027 at $812."
            if self.good
            else "Your premium is now $950.",
            "usage": usage,
        }


def test_good_model_passes_every_task() -> None:
    result = bench_personal.run_model(_Engine(True), "good", TODAY)
    assert result.passed == 4, [(t.task, t.detail) for t in result.tasks]
    assert all(t.tokens_per_second for t in result.tasks)


def test_sloppy_model_is_caught_and_not_recommended() -> None:
    sloppy = bench_personal.run_model(_Engine(False), "sloppy", TODAY)
    assert sloppy.passed == 0
    good = bench_personal.run_model(_Engine(True), "good", TODAY)
    assert bench_personal.recommend([sloppy, good]).model == "good"


def test_model_that_fails_to_load_is_reported() -> None:
    class Broken:
        def generate(self, *a, **k):
            raise RuntimeError("model not found")

    result = bench_personal.run_model(Broken(), "missing", TODAY)
    assert result.passed == 0 and "not found" in result.tasks[0].detail


def test_ollama_launch_agent_is_loopback_and_kept_alive() -> None:
    plist = plistlib.loads(
        autostart_cmd.build_ollama_plist(
            ollama_path="/Applications/Ollama.app/Contents/Resources/ollama",
            log_dir="/tmp/logs",
            keep_alive="30m",
        )
    )
    assert plist["ProgramArguments"][-1] == "serve"
    assert plist["EnvironmentVariables"]["OLLAMA_HOST"] == "127.0.0.1:11434"
    assert plist["EnvironmentVariables"]["OLLAMA_KEEP_ALIVE"] == "30m"
    assert plist["RunAtLoad"] is True and plist["KeepAlive"] is True


def test_server_agent_waits_for_ollama_and_restarts() -> None:
    plist = plistlib.loads(
        build_server_plist(shield_path="/x/shield", working_dir="/x", log_dir="/tmp")
    )
    assert plist["EnvironmentVariables"]["SHIELD_WAIT_FOR_ENGINE"] == "180"
    assert plist["RunAtLoad"] and plist["KeepAlive"] == {"SuccessfulExit": False}


def test_server_wait_only_when_asked(monkeypatch) -> None:
    import importlib
    from types import SimpleNamespace

    serve = importlib.import_module("shield.cli.serve")
    waited = []
    monkeypatch.setattr(
        "shield.cli.briefing_cmd._ollama_ready",
        lambda host, s: waited.append(s) or True,
    )
    config = SimpleNamespace(engine=SimpleNamespace(ollama_host=""))
    monkeypatch.delenv("SHIELD_WAIT_FOR_ENGINE", raising=False)
    serve._wait_for_local_engine(config)
    monkeypatch.setenv("SHIELD_WAIT_FOR_ENGINE", "180")
    serve._wait_for_local_engine(config)
    assert waited == [180.0]


def test_autostart_install_sets_up_everything(tmp_path, monkeypatch) -> None:
    from click.testing import CliRunner

    calls = []
    monkeypatch.setattr(autostart_cmd.sys, "platform", "darwin")
    monkeypatch.setattr(autostart_cmd, "_agents_dir", lambda: tmp_path)
    monkeypatch.setattr(autostart_cmd, "ollama_binary", lambda: "/usr/local/bin/ollama")
    monkeypatch.setattr(
        autostart_cmd, "_launchctl", lambda *a: calls.append(a) or _Done(0)
    )
    monkeypatch.setattr(autostart_cmd, "login_items", lambda: ["Ollama"])
    monkeypatch.setattr(autostart_cmd, "_TAILSCALE_APP", str(tmp_path))  # "installed"
    scripts = []
    monkeypatch.setattr(
        autostart_cmd, "_osascript", lambda s, timeout=20: scripts.append(s) or (0, "")
    )
    invoked = []
    import shield.cli.briefing_cmd as briefing
    import shield.cli.remote_cmd as remote

    monkeypatch.setattr(
        remote.install_server, "callback", lambda: invoked.append("server")
    )
    monkeypatch.setattr(
        briefing.install_schedule, "callback", lambda at="": invoked.append("briefing")
    )
    result = CliRunner().invoke(autostart_cmd.autostart, ["install"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "com.shield.ollama.plist").exists()
    assert invoked == ["server", "briefing"]
    assert any("make login item" in s and "hidden:true" in s for s in scripts)
    assert "Ollama app is also in Login Items" in result.output
    assert "pmset -a autorestart 1" in result.output


class _Done:
    def __init__(self, code):
        self.returncode = code
        self.stderr = ""
        self.stdout = ""


def test_tls_internal_error_gets_a_fix() -> None:
    from shield.cli.remote_cmd import _tls_hint

    hints = _tls_hint(
        "[SSL: TLSV1_ALERT_INTERNAL_ERROR] tlsv1 alert internal error (_ssl.c:1035)",
        "https://mac.tail1234.ts.net",
    )
    text = "\n".join(hints)
    assert "HTTPS Certificates" in text and "https://mac.tail1234.ts.net" in text
    assert _tls_hint("Connection refused", "https://x") == []
    timeout = "\n".join(
        _tls_hint(
            "_ssl.c:1018: The handshake operation timed out",
            "https://m.wolverine-hadar.ts.net",
        )
    )
    assert (
        "still getting the HTTPS certificate" in timeout
        and "wolverine-hadar" in timeout
    )


def _health_output(monkeypatch, pmset_text):
    from click.testing import CliRunner

    class Done:
        returncode = 0
        stdout = pmset_text
        stderr = ""

    monkeypatch.setattr(autostart_cmd.sys, "platform", "darwin")
    monkeypatch.setattr(autostart_cmd, "_launchctl", lambda *a: Done())
    monkeypatch.setattr(autostart_cmd, "_http_ok", lambda *a, **k: True)
    monkeypatch.setattr("shield.cli.remote_cmd.tailscale_binary", lambda: None)
    monkeypatch.setattr(autostart_cmd.subprocess, "run", lambda *a, **k: Done())
    return CliRunner().invoke(autostart_cmd.health).output


def test_health_on_a_macbook_does_not_flag_power_cuts(monkeypatch) -> None:
    laptop = _health_output(monkeypatch, " standby 1\n sleep 1\n")
    assert "not needed on a MacBook" in laptop and "✗" not in laptop.split("Power")[-1]
    desktop = _health_output(monkeypatch, " autorestart 0\n sleep 1\n")
    assert "✗ Restart after a power cut" in desktop
