# ruff: noqa: E501
"""Events said in one sentence are prepared for approval without the model."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from shield.agents.event_parse import parse

TZ = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 13, 10, 0, tzinfo=TZ)  # a Sunday morning


@pytest.mark.parametrize(
    "said,title,start,end,location,calendar",
    [
        ("add dentist on Friday at 3pm to my calendar", "Dentist", "2026-12-18 15:00", None, "", ""),
        ("Add Dentist on Friday at 3 p.m.", "Dentist", "2026-12-18 15:00", None, "", ""),
        ("schedule lunch with Priya tomorrow at noon at Olive Garden", "Lunch with Priya", "2026-12-14 12:00", None, "Olive Garden", ""),
        ("put Ria's recital on Dec 18 at 6:30pm on my Family calendar", "Ria's recital", "2026-12-18 18:30", None, "", "Family"),
        ("add team sync on 12/18 from 2 to 3pm", "Team sync", "2026-12-18 14:00", "2026-12-18 15:00", "", ""),
        ("book a haircut next Saturday at 10am for 30 minutes", "Haircut", "2026-12-19 10:00", "2026-12-19 10:30", "", ""),
        ("create an event for parent teacher meeting on the 22nd at 4", "Parent teacher meeting", "2026-12-22 16:00", None, "", ""),
        ("add dinner at Bass Pro Shops, Sayreville on Sunday at 4:30pm", "Dinner", "2026-12-20 16:30", None, "Bass Pro Shops, Sayreville", ""),
        ("add New Year brunch on Jan 1 at 11am", "New Year brunch", "2027-01-01 11:00", None, "", ""),
    ],
)
def test_reads_clear_sentences(said, title, start, end, location, calendar):
    event = parse(said, NOW)
    assert event is not None, said
    assert event.title == title
    assert event.start.strftime("%Y-%m-%d %H:%M") == start
    assert (event.end.strftime("%Y-%m-%d %H:%M") if event.end else None) == end
    assert event.location == location and event.calendar == calendar


def test_all_day():
    event = parse("add Diwali party on December 20 all day", NOW)
    assert event.all_day and event.start.date().isoformat() == "2026-12-20"


@pytest.mark.parametrize(
    "said",
    [
        "add milk to Costco",
        "add dentist to my calendar",  # no day or time: the assistant asks
        "schedule a meeting with Bob",
        "add call mum to my reminders at 6pm",
        "add eggs to my shopping list tomorrow at 5",
        "add dentist today at 9am",  # already past
    ],
)
def test_leaves_unclear_or_other_requests(said):
    assert parse(said, NOW) is None


def test_fast_path_prepares_it_for_approval(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIELD_HOME", str(tmp_path))
    from shield.actions import store as store_mod
    from shield.agents import fast_path

    monkeypatch.setattr(store_mod, "_store", None)
    found = fast_path.answer("add dentist on Friday at 3pm", today=NOW.date(), now=NOW)
    assert found.intent == "calendar_proposal"
    assert found.text.startswith("Ready for your approval: Add 'Dentist' on Fri Dec 18, 3:00 PM.")
    waiting = store_mod.get_store().list(["pending"])
    assert [a.kind for a in waiting] == ["calendar_create"]
    assert waiting[0].payload["start"].startswith("2026-12-18T15:00")
