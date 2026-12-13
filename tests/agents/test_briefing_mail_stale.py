"""An empty mail window says so when the Mail app has stopped syncing."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from shield.agents.briefing_builder import build_briefing

NOW = datetime(2026, 12, 14, 7, 0, tzinfo=ZoneInfo("America/New_York"))


def _spoken(stats):
    payload = {"mail": [], "mail_stats": stats, "calendar": []}
    return build_briefing(payload, now=NOW, sections=("messages",)).spoken


def test_no_mail_and_mail_is_current() -> None:
    fresh = (NOW - timedelta(hours=1)).timestamp()
    text = _spoken({"in_window": 0, "newest_stored": fresh})
    assert "No new email arrived in the last 24 hours." in text


def test_no_mail_because_mail_stopped_syncing() -> None:
    old = (NOW - timedelta(days=2, hours=3)).timestamp()
    text = _spoken({"in_window": 0, "newest_stored": old})
    assert "hasn't downloaded anything since Saturday at 4:00 AM" in text
    assert "No new email arrived" not in text


def test_without_the_timestamp_nothing_changes() -> None:
    assert "No new email arrived" in _spoken({"in_window": 0})


def test_collector_reports_a_stalled_mail_app(monkeypatch) -> None:
    import time

    from shield.core.registry import ConnectorRegistry
    from shield.tools import digest_collect

    class StaleMail:
        newest_stored = time.time() - 3 * 86400
        account_stats: dict = {}
        _error = None

        def is_connected(self):
            return True

        def sync(self, **kwargs):
            return iter([])

    monkeypatch.setattr(ConnectorRegistry, "contains", staticmethod(lambda s: True))
    monkeypatch.setattr(ConnectorRegistry, "get", staticmethod(lambda s: StaleMail))
    result = digest_collect.DigestCollectTool().execute(sources=["apple_mail"])
    errors = " ".join(result.metadata.get("errors") or [])
    assert "hasn't stored a new message" in errors


def test_greeting_follows_the_time_of_day() -> None:
    from shield.agents.briefing_builder import greeting, part_of_day

    at = lambda h, m=0: NOW.replace(hour=h, minute=m)  # noqa: E731
    assert greeting(at(6, 30)) == "Good morning"
    assert greeting(at(13)) == "Good afternoon"
    assert greeting(at(18, 24)) == "Good evening"
    assert greeting(at(1)) == "Good evening"
    assert part_of_day(at(23)) == "tonight"
    payload = {"mail": [], "mail_stats": {"in_window": 0}, "calendar": []}
    text = build_briefing(payload, now=at(18, 24), sections=("messages",)).spoken
    assert text.startswith("Good evening, sir.")
