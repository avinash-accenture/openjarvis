"""Calendar through EventKit (macOS 14+), with fake EventKit/Foundation."""

from __future__ import annotations

import sys
import types
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from openjarvis.connectors import apple_calendar_eventkit as ek
from openjarvis.connectors.apple_calendar import AppleCalendarConnector

TZ = ZoneInfo("America/New_York")


class _Date:
    def __init__(self, dt: datetime) -> None:
        self._ts = dt.timestamp()

    def timeIntervalSince1970(self) -> float:  # noqa: N802
        return self._ts


class _Named:
    def __init__(self, value: str) -> None:
        self._value = value

    def title(self) -> str:
        return self._value

    def name(self) -> str:
        return self._value


class _Event:
    def __init__(
        self,
        title,
        start,
        end,
        *,
        all_day=False,
        calendar="Home",
        location="",
        uid="uid-1",
        tz="America/New_York",
    ):
        self._v = dict(
            title=title,
            start=start,
            end=end,
            all_day=all_day,
            calendar=calendar,
            location=location,
            uid=uid,
            tz=tz,
        )

    def title(self):
        return self._v["title"]

    def startDate(self):
        return _Date(self._v["start"])  # noqa: N802

    def endDate(self):
        return _Date(self._v["end"])  # noqa: N802

    def isAllDay(self):
        return self._v["all_day"]  # noqa: N802

    def calendar(self):
        return _Named(self._v["calendar"])

    def location(self):
        return self._v["location"]

    def notes(self):
        return None

    def eventIdentifier(self):
        return self._v["uid"]  # noqa: N802

    def calendarItemIdentifier(self):
        return self._v["uid"]  # noqa: N802

    def timeZone(self):
        return _Named(self._v["tz"])  # noqa: N802

    def hasAttendees(self):
        return False  # noqa: N802


@pytest.fixture
def fake_eventkit(monkeypatch):
    state = {"status": 3, "events": [], "requested": 0, "window": None}

    class Store:
        @staticmethod
        def authorizationStatusForEntityType_(kind):  # noqa: N802
            return state["status"]

        @classmethod
        def alloc(cls):
            return cls()

        def init(self):
            return self

        def requestFullAccessToEventsWithCompletion_(self, handler):  # noqa: N802
            state["requested"] += 1
            state["status"] = 3
            handler(True, None)

        def predicateForEventsWithStartDate_endDate_calendars_(self, s, e, c):  # noqa: N802
            state["window"] = (s.ts, e.ts)
            return "predicate"

        def eventsMatchingPredicate_(self, predicate):  # noqa: N802
            return state["events"]

    class NSDate:
        def __init__(self, ts):
            self.ts = ts

        @classmethod
        def dateWithTimeIntervalSince1970_(cls, ts):  # noqa: N802
            return cls(ts)

    eventkit = types.SimpleNamespace(EKEventStore=Store, EKEntityTypeEvent=0)
    foundation = types.SimpleNamespace(NSDate=NSDate)
    monkeypatch.setitem(sys.modules, "EventKit", eventkit)
    monkeypatch.setitem(sys.modules, "Foundation", foundation)
    # Patch the module's checks, not sys.platform (that would be global).
    monkeypatch.setattr(ek, "available", lambda: True)
    monkeypatch.setattr(ek, "macos_major", lambda: 26)
    return state


def test_eventkit_is_used_on_macos_14_plus(fake_eventkit) -> None:
    assert ek.should_use("auto") is True
    assert ek.should_use("sqlite") is False
    assert AppleCalendarConnector(backend="auto").is_connected() is True


def test_events_become_the_same_documents(fake_eventkit) -> None:
    fake_eventkit["events"] = [
        _Event(
            "Dentist",
            datetime(2026, 11, 26, 14, 0, tzinfo=TZ),
            datetime(2026, 11, 26, 15, 0, tzinfo=TZ),
            location="Main St",
        ),
        _Event(
            "Thanksgiving",
            datetime(2026, 11, 26, 0, 0, tzinfo=TZ),
            datetime(2026, 11, 26, 23, 59, 59, tzinfo=TZ),
            all_day=True,
            uid="uid-2",
        ),
    ]
    docs = list(AppleCalendarConnector(backend="eventkit", days_ahead=2).sync())
    by_title = {d.title: d for d in docs}
    timed = by_title["Dentist"].metadata
    assert timed["start"].startswith("2026-11-26T14:00:00")
    assert timed["all_day"] is False and timed["location"] == "Main St"
    assert timed["calendar"] == "Home"
    all_day = by_title["Thanksgiving"].metadata
    assert all_day["start"] == "2026-11-26"
    assert all_day["end"] == "2026-11-27"  # exclusive end, like the SQLite reader
    assert by_title["Dentist"].doc_id.startswith("apple_calendar:uid-1:")
    assert [d.title for d in docs] == ["Thanksgiving", "Dentist"]  # sorted by start


def test_permission_is_requested_once_then_events_read(fake_eventkit) -> None:
    fake_eventkit["status"] = 0
    list(AppleCalendarConnector(backend="eventkit").sync())
    assert fake_eventkit["requested"] == 1


def test_denied_permission_is_explained(fake_eventkit) -> None:
    fake_eventkit["status"] = 2
    with pytest.raises(PermissionError, match="calendar doctor"):
        list(AppleCalendarConnector(backend="eventkit").sync())


def test_falls_back_to_sqlite_without_eventkit(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(ek, "available", lambda: False)
    connector = AppleCalendarConnector(db_path=str(tmp_path / "none"), backend="auto")
    assert connector._uses_eventkit() is False
    assert connector.is_connected() is False


def test_calendar_doctor(fake_eventkit) -> None:
    from click.testing import CliRunner

    from openjarvis.cli.calendar_cmd import calendar

    fake_eventkit["events"] = [
        _Event(
            "Standup",
            datetime(2026, 11, 26, 9, 30, tzinfo=TZ),
            datetime(2026, 11, 26, 9, 45, tzinfo=TZ),
        )
    ]
    result = CliRunner().invoke(calendar, ["doctor"])
    assert result.exit_code == 0, result.output
    assert "Backend: EventKit" in result.output
    assert "Standup" in result.output
