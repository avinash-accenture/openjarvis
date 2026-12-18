# ruff: noqa: E501
"""The router trace and the shield router command."""

from click.testing import CliRunner

from shield.router import classify, trace


def test_record_and_cli(monkeypatch) -> None:
    from shield.cli.router_cmd import router

    route = classify("add milk to Costco")
    trace.record(source="chat", text="add milk to Costco", route=route,
                 answered_by="fast_path:lists", ms=12.0)
    trace.record(source="chat", text="tell me about Rome", route=classify("tell me about Rome"),
                 answered_by="model", ms=8000.0, model="qwen3.5:4b")
    entries = trace.read(10)
    assert entries[-2]["tier"] == 0 and entries[-1]["tier"] == 2
    assert oct(trace.path().stat().st_mode)[-3:] == "600"
    out = CliRunner().invoke(router, ["stats"]).output
    assert "plain code" in out and "model" in out
    out = CliRunner().invoke(router, ["misses"]).output
    assert "tell me about Rome" in out and "add milk" not in out
    out = CliRunner().invoke(router, ["explain", "add", "dentist", "on", "Friday", "at", "3pm"]).output
    assert "calendar.create" in out and "approval" in out


def test_text_can_be_left_out(monkeypatch) -> None:
    from shield.core.config import load_config

    cfg = load_config()
    monkeypatch.setattr(cfg.router, "trace_text", False)
    monkeypatch.setattr("shield.core.config.load_config", lambda *a, **k: cfg)
    trace.record(source="chat", text="private words", route=None, answered_by="model", ms=1)
    assert "text" not in trace.read(1)[-1]
