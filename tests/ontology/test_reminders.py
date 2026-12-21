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
    assert plans["Meet Maya at the bus"].skipped == "No school: Winter break (about-me)"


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
    assert "Wed Dec 23:" in out and "1:35 PM: Meet Maya at the bus (for Maya)  [Half day (about-me), time moved]" in out
    assert "Looks good." in out


def test_today_uses_the_same_plan(store):
    from shield.ontology.answers import answer

    found = answer("what am I handling today?", _at(23, "08:00").date(), store)
    assert "1:35 PM: Meet Maya at the bus (for Maya) [Half day (about-me), time moved]" in found.text
    found = answer("what am I handling today?", _at(28, "08:00").date(), store)
    assert "7:00 PM: Take the bins out" in found.text
    assert "Not today: Meet Maya at the bus (no school: Winter break (about-me))." in found.text


EARLY = """
[me]
name = "Alex Example"

[[person]]
name = "Maya"
relation = "child_of me"

[[school]]
name = "Lincoln Elementary"
relation = "Maya attends this"
calendar = "Lincoln Elementary"
early_dismissal = "-2h"
school_end = { time = "15:10", days = "Mon-Fri" }

[[fact]]
who = "Maya"
attribute = "bus_dropoff"
time = "15:27"
days = "Mon-Fri"

[[responsibility]]
title = "Walk to the evening bus"
owner = "me"
for = "Maya"
area = "school"
cadence = "weekdays"
time = "bus_dropoff -10m"

[[responsibility]]
title = "Check homework"
owner = "me"
for = "Maya"
cadence = "weekdays"
time = "15:45"
"""


def test_calendar_early_dismissal_moves_times_by_the_school_shift(tmp_path, monkeypatch):
    from shield.ontology.answers import answer

    monkeypatch.setattr(school_days, "_read_calendar",
                        lambda s, e: [_Doc("Early Dismissal for Teacher and Students", "2026-12-23", "2026-12-24")])
    school_days.clear_cache()
    path = tmp_path / "about-me.toml"
    path.write_text(EARLY)
    s = OntologyStore(tmp_path / "o.db")
    assert not import_file(path, s).errors
    wed = _at(23, "08:00").date()
    plans = {p.responsibility.title: p for p in reminders.plan_day(s, wed)}
    walk = plans["Walk to the evening bus"]
    assert walk.at_time == "13:17"
    assert walk.note == "Early Dismissal for Teacher and Students (school calendar), time moved"
    assert plans["Check homework"].at_time == "15:45" and plans["Check homework"].note == ""  # not a school-area time
    s.responsibility("Walk at a fixed time", owner=s.me(), for_whom=s.resolve("Maya"), area="school", cadence="weekdays", at_time="15:17")
    s.responsibility("Morning walk", owner=s.me(), for_whom=s.resolve("Maya"), area="school", cadence="weekdays", at_time="08:21")
    s.responsibility("Homework", owner=s.me(), for_whom=s.resolve("Maya"), area="school", cadence="weekdays", at_time="15:45")
    day = {p.responsibility.title: p for p in reminders.plan_day(s, wed)}
    assert day["Walk at a fixed time"].at_time == "15:17" and "fixed time: won't move" in day["Walk at a fixed time"].note
    # The morning and later evening aren't moved by an early dismissal: no advice.
    assert day["Morning walk"].note == "Early Dismissal for Teacher and Students (school calendar)"
    assert day["Homework"].note == "Early Dismissal for Teacher and Students (school calendar)"
    [r] = reminders.due(s, _at(23, "13:10"), 10)
    assert r.body == "1:17 PM for Maya (Early Dismissal for Teacher and Students)"
    # The usual day is unchanged.
    assert {p.responsibility.title: p for p in reminders.plan_day(s, _at(22, "08:00").date())}["Walk to the evening bus"].at_time == "15:17"
    found = answer("when is the bus home on the 23rd?", _at(21, "08:00").date(), s)
    assert found.text == ("Wed Dec 23 is Early Dismissal for Teacher and Students. "
                          "Maya's afternoon bus Wed Dec 23: 1:27 PM.")
    found = answer("when does school end on Dec 23?", _at(21, "08:00").date(), s)
    assert "School ends Wed Dec 23: 1:10 PM." in found.text
    school_days.clear_cache()


def test_check_spots_swapped_bus_times(tmp_path, monkeypatch):
    from shield.cli.about_cmd import about
    from shield.ontology import importer

    swapped = EARLY.replace('attribute = "bus_dropoff"\ntime = "15:27"', 'attribute = "bus_pickup"\ntime = "15:27"') + \
        '\n[[fact]]\nwho = "Maya"\nattribute = "bus_dropoff"\ntime = "08:31"\ndays = "Mon-Fri"\n'
    path = tmp_path / "about-me.toml"
    path.write_text(swapped)
    monkeypatch.setattr(importer, "about_path", lambda: path)
    out = CliRunner().invoke(about, ["check", "--days", "1"]).output
    assert "Maya: bus_pickup (15:27) is later than bus_dropoff (08:31). They look swapped" in out


def test_the_day_is_in_time_order(tmp_path, monkeypatch):
    monkeypatch.setattr(school_days, "_read_calendar", lambda s, e: [])
    school_days.clear_cache()
    path = tmp_path / "about-me.toml"
    path.write_text(EARLY + """
[[responsibility]]
title = "Pack lunch"
owner = "me"
for = "Maya"
cadence = "weekdays"
time = "08:00"
importance = "low"

[[responsibility]]
title = "Morning walk"
owner = "me"
for = "Maya"
area = "school"
cadence = "weekdays"
time = "08:21"
importance = "high"

[[responsibility]]
title = "Call the plumber"
owner = "me"
cadence = "weekdays"

[[responsibility]]
title = "Renew passport"
owner = "me"
cadence = "weekdays"
importance = "critical"
""")
    s = OntologyStore(tmp_path / "o.db")
    assert not import_file(path, s).errors
    plans = reminders.plan_day(s, _at(22, "08:00").date())
    assert [(p.at_time, p.responsibility.title) for p in plans] == [
        ("", "Renew passport"), ("08:00", "Pack lunch"), ("08:21", "Morning walk"), ("15:17", "Walk to the evening bus"),
        ("15:45", "Check homework"), ("", "Call the plumber"),
    ]


def test_responsibility_place_shows_and_falls_back_to_the_bus_stop(tmp_path, monkeypatch):
    from shield.cli.about_cmd import about
    from shield.ontology import importer

    monkeypatch.setattr(school_days, "_read_calendar", lambda s, e: [])
    school_days.clear_cache()
    path = tmp_path / "about-me.toml"
    path.write_text(ABOUT.replace('time = "15:35"\ndays = "Mon-Fri"', 'time = "15:35"\ndays = "Mon-Fri"\nplace = "Oak Street stop"') + """
[[place]]
name = "Oak Street stop"

[[place]]
name = "Sunrise Dance Studio"

[[responsibility]]
title = "Dance class"
owner = "me"
for = "Maya"
cadence = "weekly"
days = "Tue"
time = "17:00"
place = "Sunrise Dance Studio"
""")
    s = OntologyStore(tmp_path / "o.db")
    assert not import_file(path, s).errors
    [bus] = reminders.due(s, _at(22, "15:30"), 10)
    assert bus.body == "3:35 PM for Maya at Oak Street stop"  # no place of its own: the bus stop
    [dance] = reminders.due(s, _at(22, "16:55"), 10)
    assert dance.body == "5:00 PM for Maya at Sunrise Dance Studio"
    monkeypatch.setattr(importer, "about_path", lambda: path)
    out = CliRunner().invoke(about, ["check", "--days", "7"]).output
    assert "Dance class (for Maya) @ Sunrise Dance Studio" in out


def test_old_store_gets_the_place_column(tmp_path):
    import sqlite3

    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.executescript("CREATE TABLE responsibilities (id INTEGER PRIMARY KEY, title TEXT NOT NULL, owner_id INTEGER, for_id INTEGER, "
                      "area TEXT NOT NULL DEFAULT '', cadence TEXT NOT NULL DEFAULT 'once', days TEXT NOT NULL DEFAULT '', "
                      "at_time TEXT NOT NULL DEFAULT '', due TEXT NOT NULL DEFAULT '', importance TEXT NOT NULL DEFAULT 'normal', "
                      "status TEXT NOT NULL DEFAULT 'active', notes TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT 'you');"
                      "INSERT INTO responsibilities (title) VALUES ('Old one');")
    con.commit()
    con.close()
    s = OntologyStore(db)
    [r] = s.responsibilities()
    assert (r.title, r.place) == ("Old one", "")


FULL_NAME = ABOUT.replace('name = "Maya"\n', 'name = "Maya Q Example"\n').replace('"Maya', '"Maya Q Example').replace(
    '"Maya Q Example Q Example"', '"Maya Q Example"').replace("Meet Maya Q Example at", "Meet Maya at")


@pytest.fixture
def full_name_store(tmp_path, monkeypatch):
    monkeypatch.setattr(school_days, "_read_calendar", lambda s, e: [])
    school_days.clear_cache()
    path = tmp_path / "about-me.toml"
    path.write_text(FULL_NAME)
    s = OntologyStore(tmp_path / "ontology.db")
    assert not import_file(path, s).errors
    yield s
    school_days.clear_cache()


def test_first_name_is_enough_and_i_pick_up_means_the_bus_home(full_name_store):
    from datetime import date

    from shield.ontology.answers import answer

    today = date(2026, 12, 21)
    found = answer("when do I have to pick up Maya this week from bus stop?", today, full_name_store)
    assert found is not None
    assert found.text.splitlines() == [
        "Maya Q Example's afternoon bus:",
        "- Mon Dec 21: 3:35 PM",
        "- Tue Dec 22: 3:35 PM",
        "- Wed Dec 23 (Half day): 1:35 PM",
        "- Thu Dec 24: no school (Winter break)",
        "- Fri Dec 25: no school (Winter break)",
    ]
    assert "3:35 PM" in answer("when do I pick up Maya?", today, full_name_store).text
    assert answer("when do I pick up Maya from dance?", today, full_name_store) is None


def test_first_name_shared_by_two_people_isnt_guessed(tmp_path):
    s = OntologyStore(tmp_path / "o.db")
    s.entity("person", "Sam One")
    s.entity("person", "Sam Two")
    s.entity("person", "Jo Three")
    assert [e.name for e in s.mentioned("is Sam here, or Jo?")] == ["Jo Three"]


def test_today_and_the_rest_of_this_week(full_name_store):
    from datetime import date

    from shield.ontology.answers import answer

    found = answer("when should I pick up Maya today and rest of this week from the bus stop?", date(2026, 12, 21), full_name_store)
    assert found is not None and found.text.splitlines()[1:4] == [
        "- Mon Dec 21: 3:35 PM", "- Tue Dec 22: 3:35 PM", "- Wed Dec 23 (Half day): 1:35 PM"]
