# ruff: noqa: E501
"""Collection stays inside its time budget."""

from __future__ import annotations

from shield.tools import digest_collect
from shield.tools.digest_collect import DigestCollectTool


def test_tool_limit_leaves_room_for_the_budget() -> None:
    tool = DigestCollectTool()
    assert tool.spec.timeout_seconds >= 240 + 30


def test_quick_skips_model_and_weather(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(digest_collect, "_summarize_selected", lambda *a, **k: calls.append("summary") or {})
    monkeypatch.setattr(digest_collect, "_add_event_weather", lambda events: calls.append("weather"))
    result = DigestCollectTool().execute(sources=[], quick=True, max_summaries=3, summary_model="m")
    assert result.success
    assert calls == []


def test_full_run_adds_weather(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(digest_collect, "_add_event_weather", lambda events: calls.append("weather"))
    assert DigestCollectTool().execute(sources=[]).success
    assert calls == ["weather"]


def test_summaries_get_only_the_time_left(monkeypatch) -> None:
    """With 100 s left of the budget, summaries get 40 s, not 150."""
    budgets = []
    monkeypatch.setattr(
        digest_collect, "_summarize_selected", lambda *a, **k: budgets.append(k["time_budget"]) or {}
    )

    class Mail:
        def __init__(self):
            self._error = None
            self.account_stats = {}

        def is_connected(self):
            return True

        def sync(self, **kwargs):
            return iter([])

    from shield.core.registry import ConnectorRegistry

    monkeypatch.setattr(ConnectorRegistry, "contains", classmethod(lambda cls, name: True))
    monkeypatch.setattr(ConnectorRegistry, "get", classmethod(lambda cls, name: Mail))
    DigestCollectTool().execute(
        sources=["apple_mail"], max_summaries=3, summary_model="m", time_limit=100
    )
    assert budgets and 30 < budgets[0] <= 40
