"""``shield calendar doctor`` shows where approved events go."""

import types

import click
from click.testing import CliRunner

from shield.cli import calendar_cmd
from shield.connectors import apple_calendar_eventkit as ek


class _Cal:
    def __init__(self, title, account, kind):
        self._t, self._a, self._k = title, account, kind

    def title(self):
        return self._t

    def source(self):
        return types.SimpleNamespace(title=lambda: self._a, sourceType=lambda: self._k)

    def allowsContentModifications(self):  # noqa: N802
        return True


def test_lists_calendars_and_flags_mac_only(monkeypatch) -> None:
    local, home = _Cal("Calendar", "On My Mac", 0), _Cal("Home", "iCloud", 2)

    class Store:
        @classmethod
        def alloc(cls):
            return cls()

        def init(self):
            return self

        def defaultCalendarForNewEvents(self):  # noqa: N802
            return local

        def calendarsForEntityType_(self, kind):  # noqa: N802
            return [local, home]

    kit = types.SimpleNamespace(EKEventStore=Store)
    monkeypatch.setattr(ek, "_eventkit", lambda: kit)
    monkeypatch.setattr(
        "shield.actions.calendar_exec._configured_calendar", lambda: ""
    )

    @click.command()
    def run() -> None:
        calendar_cmd._show_calendars()

    out = CliRunner().invoke(run).output
    assert "New events go to: Calendar [macOS default]" in out
    assert "Home" in out and "iCloud" in out
    assert "only on this Mac" in out and "calendar.default_calendar" in out
