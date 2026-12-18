# ruff: noqa: E501
"""Phone reminders for timed responsibilities, moved by half days and
skipped on days with no school. Placeholder names."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from click.testing import CliRunner

from shield.ontology import reminders, school_days
from shield.ontology.importer import import_file
from shield.ontology.store import OntologyStore

NY = ZoneInfo("America/New_York")

ABOUT = """
[me]
name = "Alex Example"

[[person]]
name = "Maya"
relation = "child_of me"

[[school]]
name = "Lincoln Elementary"
relation = "Maya attends this"
calendar = "Lincoln Elementary"

[[fact]]
who = "Maya"
attribute = "bus_dropoff"
time = "15:35"
days = "Mon-Fri"

[[responsibility]]
title = "Meet Maya at the bus"
owner = "me"
for = "Maya"
area = "school"
cadence = "weekdays"
time = "bus_dropoff"

[[responsibility]]
title = "Take the bins out"
owner = "me"
area = "home"
cadence = "weekly"
days = "Mon"
time = "19:00"

[[special_day]]
date = "2026-12-23"
name = "Half day"
who = "Maya"
bus_dropoff = "-2h"

[[special_day]]
date = "2026-12-24"
to = "2027-01-01"
name = "Winter break"
no_school = true
"""


class _Doc:
    def __init__(self, title, start, end):
        self.title = title
        self.metadata = {"start": start, "end": end, "calendar": "Lincoln Elementary", "all_day": True}


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(school_days, "_read_calendar", lambda s, e: [_Doc("Teacher Planning Day", "2027-01-04", "2027-01-05")])
    school_days.clear_cache()
    path = tmp_path / "about-me.toml"
    path.write_text(ABOUT)
    s = OntologyStore(tmp_path / "ontology.db")
    result = import_file(path, s)
    assert not result.errors, result.errors
    yield s
    school_days.clear_cache()


def _at(day, hhmm):
    h, m = (int(x) for x in hhmm.split(":"))
    return datetime(2026 if day > 4 else 2027, 12 if day > 4 else 1, day, h, m, tzinfo=NY)


def test_reminder_follows_the_usual_bus(store):
    assert reminders.due(store, _at(22, "15:20"), 10) == []  # too early
    [r] = reminders.due(store, _at(22, "15:26"), 10)
    assert (r.title, r.body) == ("Meet Maya at the bus", "3:35 PM for Maya")
    assert reminders.due(store, _at(22, "15:35"), 10) == []  # the time has come: no reminder after


def test_half_day_moves_the_reminder(store):
    [r] = reminders.due(store, _at(23, "13:30"), 10)
    assert r.body == "1:35 PM for Maya (Half day)"
    assert reminders.due(store, _at(23, "15:30"), 10) == []


def test_no_school_skips_school_reminders_only(store):
    assert reminders.due(store, _at(28, "15:30"), 10) == []  # winter break (about-me)
    assert reminders.due(store, _at(4, "15:30"), 10) == []  # school calendar day off
    [bins] = reminders.due(store, _at(28, "18:55"), 10)  # not a school thing
    assert bins.title == "Take the bins out"
    plans = {p.responsibility.title: p for p in reminders.plan_day(store, _at(28, "08:00").date())}
    assert plans["Meet Maya at the bus"].skipped == "No school: Winter break"


def test_each_reminder_is_sent_once(store, monkeypatch, tmp_path):
    from shield.push import devices, notify

    sent = []
    monkeypatch.setattr(reminders, "_sent_path", lambda: tmp_path / "sent.json")
    monkeypatch.setattr(devices, "devices", lambda: [{"id": "phone"}])
    monkeypatch.setattr(notify, "send_all", lambda message, **kw: sent.append((message, kw)))
    reminders.check_once(_at(22, "15:26"), store)
    reminders.check_once(_at(22, "15:27"), store)
    assert len(sent) == 1
    message, kw = sent[0]
    assert message["title"] == "Meet Maya at the bus" and kw == {"topic": "reminders", "urgency": "high"}
    assert oct((tmp_path / "sent.json").stat().st_mode)[-3:] == "600"


def test_check_command_explains_without_loading(tmp_path, monkeypatch):
    from shield.cli.about_cmd import about
    from shield.ontology import importer
    from shield.tools import personal_data

    path = tmp_path / "about-me.toml"
    path.write_text(ABOUT + '\n[[responsibility]]\ntitle = "Pay tuition"\nonwer = "me"\ntime = "9am"\n')
    monkeypatch.setattr(importer, "about_path", lambda: path)
    monkeypatch.setattr(personal_data, "today_local", lambda: _at(21, "08:00").date())
    out = CliRunner().invoke(about, ["check", "--days", "3"]).output
    assert "'onwer' isn't used" in out
    assert "time '9am' is neither HH:MM" in out
    assert "never comes up" in out
    assert "Wed Dec 23:" in out and "1:35 PM: Meet Maya at the bus (for Maya)  [Half day]" in out
    assert "Looks good." in out


def test_today_uses_the_same_plan(store):
    from shield.ontology.answers import answer

    found = answer("what am I handling today?", _at(23, "08:00").date(), store)
    assert "1:35 PM: Meet Maya at the bus (for Maya) [Half day]" in found.text
    found = answer("what am I handling today?", _at(28, "08:00").date(), store)
    assert "7:00 PM: Take the bins out" in found.text
    assert "Not today: Meet Maya at the bus (no school: Winter break)." in found.text
