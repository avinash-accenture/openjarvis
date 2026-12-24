# ruff: noqa: E501
"""The about-me store: import, lookups, and Sam's answers. Placeholder names."""

from datetime import date
from pathlib import Path

import pytest
from click.testing import CliRunner

from shield.ontology.answers import answer
from shield.ontology.importer import import_file
from shield.ontology.store import OntologyError, OntologyStore, days_match

ABOUT = """
[me]
name = "Alex Example"
role = ["Engineer at Example Corp", "Primary contact for school", "Decision maker"]

[[person]]
name = "Jordan"
relation = "spouse_of me"
aliases = ["J"]
role = "Pharmacist"
birthday = "1990-04-12"

[[person]]
name = "Maya"
relation = "child_of me, child_of Jordan"
aliases = ["the kid"]
role = "Grade 2"
allergy = "peanuts"

[[school]]
name = "Lincoln Elementary"
relation = "Maya attends this"
school_start = { time = "08:30", days = "Mon-Fri" }
school_end = { time = "15:10", days = "Mon-Fri" }

[[organization]]
name = "Riverside Pharmacy"
relation = "Jordan works_at this"

[[place]]
name = "Elm & Main stop"

[[fact]]
who = "Maya"
attribute = "bus_pickup"
time = "07:42"
days = "Mon-Fri"
place = "Elm & Main stop"

[[fact]]
who = "Maya"
attribute = "bus_dropoff"
time = "15:35"
days = "Mon-Fri"
place = "Elm & Main stop"

[[responsibility]]
title = "Walk Maya to the bus"
owner = "me"
for = "Maya"
area = "school"
cadence = "weekdays"
time = "07:35"
importance = "high"

[[responsibility]]
title = "Swim class pickup"
owner = "me"
for = "Maya"
area = "family"
cadence = "weekly"
days = "Wed"
time = "17:00"

[[responsibility]]
title = "Renew passport"
owner = "me"
area = "travel"
due = "2026-12-16"
importance = "critical"
"""

WED = date(2026, 12, 16)


@pytest.fixture
def store(tmp_path) -> OntologyStore:
    path = tmp_path / "about-me.toml"
    path.write_text(ABOUT)
    s = OntologyStore(tmp_path / "ontology.db")
    result = import_file(path, s)
    assert not result.errors, result.errors
    return s


def test_file_is_private(store) -> None:
    assert oct(store.db_path.stat().st_mode)[-3:] == "600"


def test_names_aliases_and_relations(store) -> None:
    for text, name in [("my wife", "Jordan"), ("J", "Jordan"), ("my daughter", "Maya"),
                       ("the kid's bus", "Maya"), ("Maya's school", "Maya"), ("me", "Alex Example")]:
        assert store.resolve(text).name == name, text
    maya = store.resolve("Maya")
    assert {e.name for e in store.related(maya, "child_of")} == {"Alex Example", "Jordan"}
    # inverse and symmetric links are added automatically
    assert store.related(store.resolve("Jordan"), "parent_of")[0].name == "Maya"
    assert store.related(store.me(), "spouse_of")[0].name == "Jordan"


@pytest.mark.parametrize("question,expected,intent", [
    ("what time is Maya's bus?", "7:42 AM on weekdays, Elm & Main stop", "about.fact"),
    ("when does the kid's bus come home?", "3:35 PM", "about.fact"),
    ("where does my daughter go to school?", "Lincoln Elementary", "about.fact"),
    ("when does school end for Maya?", "3:10 PM", "about.fact"),
    ("what does my wife do?", "Pharmacist; works at Riverside Pharmacy", "about.fact"),
    ("is Maya allergic to anything?", "peanuts", "about.fact"),
    ("when is Jordan's birthday?", "1990-04-12", "about.fact"),
    ("who is Jordan?", "your spouse", "about.person"),
    ("what's my role?", "Engineer at Example Corp; Primary contact for school; Decision maker", "about.fact"),
    ("who's the decision maker?", "You: Decision maker", "about.person"),
    ("who is the primary contact for school?", "You: Primary contact for school", "about.person"),
    ("what am I handling today?", "Renew passport", "about.today"),
])
def test_answers(store, question, expected, intent) -> None:
    found = answer(question, WED, store)
    assert found is not None and expected in found.text and found.intent == intent, found


def test_today_is_ordered_and_filtered(store) -> None:
    text = answer("what do I need to take care of today?", WED, store).text
    assert text.index("Renew passport") < text.index("Walk Maya") < text.index("Swim class")
    thursday = answer("what's on my plate today?", date(2026, 12, 17), store).text
    assert "Swim class" not in thursday and "Renew passport" not in thursday and "Walk Maya" in thursday


def test_not_its_questions(store) -> None:
    for q in ["add milk to Costco", "whose birthday is coming up?", "what's on my calendar today",
              "who is the president of France?", "note: Maya's bus is late"]:
        assert answer(q, WED, store) is None, q


def test_bad_entries_change_nothing(store, tmp_path) -> None:
    bad = tmp_path / "bad.toml"
    bad.write_text(ABOUT + '\n[[person]]\nname = "Zed"\nrelation = "married_to me"\n'
                   '\n[[fact]]\nwho = "Nobody"\nattribute = "bus_pickup"\ntime = "7.42"\n')
    result = import_file(bad, store)
    assert len(result.errors) >= 2 and any("married_to" in e for e in result.errors)
    assert store.resolve("Zed") is None  # the real store was not touched


def test_vocabulary_is_enforced(store) -> None:
    with pytest.raises(OntologyError):
        store.entity("spaceship", "Enterprise")
    with pytest.raises(OntologyError):
        store.relate(store.resolve("Maya"), "attends", store.resolve("Jordan"))  # needs a school


def test_reimport_replaces(store, tmp_path) -> None:
    path = tmp_path / "about-me.toml"
    path.write_text(ABOUT.replace('time = "07:42"', 'time = "07:50"'))
    assert not import_file(path, store).errors
    assert "7:50 AM" in answer("when is Maya's bus?", WED, store).text
    assert len(store.facts(store.resolve("Maya"), "bus_pickup")) == 1


def test_days() -> None:
    assert days_match("Mon-Fri", WED) and not days_match("Mon-Fri", date(2026, 12, 19))
    assert days_match("Mon,Wed,Fri", WED) and days_match("", WED) and days_match("Fri-Mon", date(2026, 12, 20))


def test_template_imports_and_cli(tmp_path, monkeypatch) -> None:
    from shield.cli.about_cmd import about

    runner = CliRunner()
    assert "Created" in runner.invoke(about, ["init"]).output
    assert "Loaded" in runner.invoke(about, ["import"]).output
    assert "Child Name" in runner.invoke(about, ["show"]).output
    assert "spouse_of" in runner.invoke(about, ["vocab"]).output
    template = Path(__file__).parents[2] / "src/shield/ontology/about-me.example.toml"
    import tomllib

    # The template holds placeholders only: no real family names.
    data = tomllib.loads(template.read_text())
    people = [data["me"]["name"]] + [p["name"] for p in data.get("person", [])]
    assert set(people) <= {"Your Name", "Partner Name", "Child Name", "Grandparent Name"}, people


def test_router_and_fast_path(store, monkeypatch) -> None:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    import shield.ontology.store as module
    from shield.agents import fast_path
    from shield.router import classify

    monkeypatch.setattr(module, "get_store", lambda: store)
    now = datetime(2026, 12, 16, 7, 0, tzinfo=ZoneInfo("America/New_York"))
    assert classify("what time is Maya's bus?", now=now).intent == "about.fact"
    found = fast_path.answer("what time is Maya's bus?", today=now.date(), now=now)
    assert found.intent == "about" and "7:42 AM" in found.text
    assert classify("add milk to Costco", now=now).intent == "lists.add"


def test_role_list_is_one_fact_each(store) -> None:
    roles = [f.value for f in store.facts(store.me(), "role")]
    assert sorted(roles) == ["Decision maker", "Engineer at Example Corp", "Primary contact for school"]


def test_who_has_role_falls_back_to_names(store) -> None:
    # Not a role anyone has: "who is the kid" is still answered as a person.
    found = answer("who is the kid?", WED, store)
    assert found is not None and found.text.startswith("Maya"), found
    assert answer("who's the plumber?", WED, store) is None


# -- special days and the school calendar -------------------------------------

SPECIAL = ABOUT.replace('''[[school]]
name = "Lincoln Elementary"''', '''[[school]]
name = "Lincoln Elementary"
calendar = "Lincoln Elementary"''') + """
[[special_day]]
date = "2026-12-23"
name = "Half day"
who = "Maya"
bus_dropoff = "-2h"
school_end = "-2h"

[[special_day]]
date = "2026-12-24"
to = "2027-01-01"
name = "Winter break"
no_school = true
"""


class _Doc:
    def __init__(self, title, start, end, calendar="Lincoln Elementary", all_day=True):
        self.title = title
        self.metadata = {"start": start, "end": end, "calendar": calendar, "all_day": all_day}


@pytest.fixture
def special(tmp_path, monkeypatch):
    from shield.ontology import school_days

    events = [
        _Doc("Teacher Planning Day - No School", "2027-01-04", "2027-01-05"),
        _Doc("Early Dismissal", "2026-12-18", "2026-12-19"),
        _Doc("No school", "2026-12-17", "2026-12-18", calendar="Someone else's calendar"),
    ]
    monkeypatch.setattr(school_days, "_read_calendar", lambda start, end: events)
    school_days.clear_cache()
    path = tmp_path / "about-me.toml"
    path.write_text(SPECIAL)
    s = OntologyStore(tmp_path / "ontology.db")
    result = import_file(path, s)
    assert not result.errors, result.errors
    yield s
    school_days.clear_cache()


MON_21 = date(2026, 12, 21)


@pytest.mark.parametrize("question,expected", [
    # The half day: the afternoon bus and school end are 2 hours earlier.
    ("when is Maya's bus home on the 23rd?", "Wed Dec 23 is Half day. Maya's afternoon bus Wed Dec 23: 1:35 PM, Elm & Main stop."),
    ("when does school end on Dec 23?", "Wed Dec 23 is Half day. School ends Wed Dec 23: 1:10 PM."),
    # The morning bus isn't changed by the half day.
    ("what time is Maya's bus on Wednesday?", "Wed Dec 23 is Half day. Maya's morning bus Wed Dec 23: 7:42 AM"),
    # Winter break, from the about-me file.
    ("what time is Maya's bus on December 28?", "No school Mon Dec 28 (Winter break), so no bus."),
    # A day off from the school's calendar.
    ("when is the bus on Jan 4?", "No school Mon Jan 4 (Teacher Planning Day - No School), so no bus."),
    # A normal day.
    ("when does Maya's bus come home tomorrow?", "Maya's afternoon bus tomorrow: 3:35 PM"),
])
def test_special_days(special, question, expected) -> None:
    found = answer(question, MON_21, special)
    assert found is not None and found.text.startswith(expected), found


def test_usual_answer_mentions_whats_coming(special) -> None:
    found = answer("when does Maya's bus come home?", MON_21, special)
    assert found is not None
    assert "3:35 PM on weekdays" in found.text
    assert "Heads up: Wed Dec 23 is Half day: Maya's afternoon bus 1:35 PM; no school Thu Dec 24 (Winter break)" in found.text


def test_calendar_early_day_without_times(special) -> None:
    found = answer("when does the bus come home on Friday?", date(2026, 12, 14), special)
    # Fri Dec 18 is "Early Dismissal" on the school calendar; no times were given.
    assert found is not None and "Early Dismissal (from the school calendar; I don't know the new times" in found.text
    # Another calendar's "No school" doesn't count.
    found = answer("when is Maya's bus on Thursday?", date(2026, 12, 14), special)
    assert found is not None and "7:42 AM" in found.text


def test_special_day_mistakes_are_explained(tmp_path) -> None:
    from shield.ontology.importer import shift_time

    assert shift_time("15:35", "-2h") == "13:35"
    assert shift_time("15:35", "-1h30m") == "14:05"
    assert shift_time("08:30", "+90m") == "10:00"
    assert shift_time("15:35", "13:35") is None
    path = tmp_path / "about-me.toml"
    path.write_text(ABOUT + '\n[[special_day]]\ndate = "2026-12-23"\nwho = "Maya"\nbus_dropoff = "early"\n')
    result = import_file(path, OntologyStore(tmp_path / "o.db"))
    assert result.errors and "a shift like" in result.errors[0]
    path.write_text(ABOUT + '\n[[special_day]]\ndate = "23/12"\nwho = "Maya"\nno_school = true\n')
    result = import_file(path, OntologyStore(tmp_path / "o2.db"))
    assert result.errors and "YYYY-MM-DD" in result.errors[0]


def test_more_attributes_and_who_lists(tmp_path) -> None:
    path = tmp_path / "about-me.toml"
    path.write_text(ABOUT + """
[[fact]]
who = ["me", "Jordan", "Maya"]
attribute = "diet"
value = "Vegetarian, vegetarian options first"

[[fact]]
who = "Maya"
attribute = "teacher"
value = "Ms. Rivera"

[[fact]]
who = "Maya"
attribute = "size"
value = "Shoes: kids 13"

[[fact]]
who = "Maya"
attribute = "pickup_allowed"
value = "Alex, Jordan, Grandma"

[[fact]]
who = "Jordan"
attribute = "phone"
value = "555-0100"
""")
    s = OntologyStore(tmp_path / "o.db")
    result = import_file(path, s)
    assert not result.errors, result.errors
    for question, expected in [
        ("who is Maya's teacher?", "Maya's teacher: Ms. Rivera."),
        ("what's Maya's shoe size?", "Maya's sizes: Shoes: kids 13."),
        ("who is allowed to pick up Maya?", "Maya's allowed pickups: Alex, Jordan, Grandma."),
        ("what's my wife's phone number?", "Jordan's phone: 555-0100."),
        ("is Jordan vegetarian?", "Jordan's diet: Vegetarian, vegetarian options first."),
        ("am I vegetarian?", "Your diet: Vegetarian"),
        ("who is Maya's doctor?", "I don't have Maya's doctor yet."),
    ]:
        found = answer(question, WED, s)
        assert found is not None and found.text.startswith(expected), (question, found)


def test_address_on_a_place_and_a_weekday_cadence_hint(tmp_path):
    from datetime import date

    from shield.ontology.answers import answer
    from shield.ontology.importer import import_file
    from shield.ontology.store import OntologyStore

    path = tmp_path / "about-me.toml"
    path.write_text("""
[me]
name = "Alex Example"

[[organization]]
name = "Sunrise Dance Studio"
aliases = ["the dance studio"]
address = "12 Oak St, Springfield"

[[responsibility]]
title = "Dance class"
owner = "me"
area = "activities"
cadence = "weekly"
days = "Sun"
time = "11:00"
place = "Sunrise Dance Studio"
""")
    s = OntologyStore(tmp_path / "o.db")
    assert not import_file(path, s).errors
    found = answer("what's the address of the dance studio?", date(2026, 12, 21), s)
    assert found is not None and found.text == "Sunrise Dance Studio: 12 Oak St, Springfield."
    assert [r.place for r in s.responsibilities()] == ["Sunrise Dance Studio"]

    path.write_text(path.read_text().replace('cadence = "weekly"\ndays = "Sun"', 'cadence = "Sunday"'))
    errors = import_file(path, OntologyStore(tmp_path / "o2.db")).errors
    assert any('use cadence = "weekly" and days = "Sun"' in e for e in errors), errors


def test_month_end_and_leap_day_due_dates() -> None:
    from datetime import date

    from shield.ontology.store import _due_on

    def on(cadence: str, due: str, day: str) -> bool:
        return _due_on({"cadence": cadence, "due": due, "days": ""}, date.fromisoformat(day))

    # Due on the 31st: the last day of shorter months, once a month.
    assert on("monthly", "2027-01-31", "2027-01-31")
    assert on("monthly", "2027-01-31", "2027-02-28") and not on("monthly", "2027-01-31", "2027-02-27")
    assert on("monthly", "2027-01-31", "2028-02-29")  # leap year
    assert on("monthly", "2027-01-31", "2027-04-30") and not on("monthly", "2027-01-31", "2027-05-30")
    assert on("monthly", "2027-01-30", "2027-02-28") and on("monthly", "2027-01-30", "2027-03-30")
    february = [d for d in range(1, 29) if on("monthly", "2027-01-30", f"2027-02-{d:02d}")]
    assert february == [28]  # exactly once
    assert on("monthly", "2027-01-15", "2027-02-15") and not on("monthly", "2027-01-15", "2027-02-28")
    # Feb 29 yearly: Feb 28 in years without a 29th.
    assert on("yearly", "2024-02-29", "2027-02-28") and on("yearly", "2024-02-29", "2028-02-29")
    assert not on("yearly", "2024-02-29", "2028-02-28")
    assert on("yearly", "2027-06-01", "2028-06-01") and not on("yearly", "2027-06-01", "2028-07-01")


def test_quarterly_and_twice_yearly() -> None:
    from datetime import date, timedelta

    from shield.ontology.store import _due_on

    def days(cadence: str, due: str, year: int = 2027) -> list:
        start, out = date(year, 1, 1), []
        for i in range(366 if year % 4 == 0 else 365):
            d = start + timedelta(days=i)
            if _due_on({"cadence": cadence, "due": due, "days": ""}, d):
                out.append(d.strftime("%m-%d"))
        return out

    assert days("quarterly", "2027-01-15") == ["01-15", "04-15", "07-15", "10-15"]
    assert days("quarterly", "2026-11-30") == ["02-28", "05-30", "08-30", "11-30"]  # from any year
    assert days("twice_yearly", "2027-02-01, 2027-09-01") == ["02-01", "09-01"]  # not 6 months apart
    assert days("twice_yearly", "2027-03-10") == ["03-10", "09-10"]  # one date: every 6 months
    assert days("yearly", "02-01") == ["02-01"] and days("yearly", "2024-02-29") == ["02-28"]
    assert days("yearly", "2024-02-29", 2028) == ["02-29"]
    assert days("monthly", "2027-01-01, 2027-01-15")[:4] == ["01-01", "01-15", "02-01", "02-15"]


def test_cadence_spellings_and_due_lists(tmp_path) -> None:
    from shield.ontology.importer import import_file
    from shield.ontology.store import OntologyError

    path = tmp_path / "about-me.toml"
    path.write_text('[me]\nname = "Alex Example"\n\n'
                    '[[responsibility]]\ntitle = "Pay the sewer bill"\nowner = "me"\narea = "finance"\n'
                    'cadence = "twice a year"\ndue = ["2027-02-01", "2027-09-01"]\n\n'
                    '[[responsibility]]\ntitle = "Estimated taxes"\nowner = "me"\narea = "finance"\n'
                    'cadence = "Quarterly"\ndue = "2027-01-15"\n')
    store = OntologyStore(tmp_path / "o.db")
    result = import_file(path, store)
    assert result.responsibilities == 2, result.warnings
    sewer = [r for r in store.responsibilities() if r.title == "Pay the sewer bill"][0]
    assert sewer.cadence == "twice_yearly" and sewer.due == "2027-02-01, 2027-09-01"
    assert [r.title for r in store.responsibilities(day=date(2028, 9, 1))] == ["Pay the sewer bill"]
    assert [r.title for r in store.responsibilities(day=date(2028, 7, 15))] == ["Estimated taxes"]
    with pytest.raises(OntologyError, match="quarterly needs due"):
        store.responsibility("x", cadence="quarterly")
    with pytest.raises(OntologyError, match="two dates"):
        store.responsibility("x", cadence="twice_yearly", due="2027-01-01, 2027-05-01, 2027-09-01")


# -- when does school reopen? ---------------------------------------------------------------


@pytest.mark.parametrize("question", [
    "When does Maya's school reopen after the break?",
    "When does Maya school reopen after the break?",
    "when does Maya go back to school?",
    "when is the first day back for the kid?",
    "when does school start again?",
])
def test_reopen_during_a_break(special, question) -> None:
    # about-me: winter break Dec 24 - Jan 1; school calendar: no school Jan 4 (Mon).
    found = answer(question, date(2026, 12, 24), special)
    assert found is not None, question
    assert "off for Winter break (from about-me)" in found.text and "reopens Tue Jan 5" in found.text, found.text


def test_next_school_day_and_next_break(special) -> None:
    found = answer("when is Maya's next school day?", date(2026, 12, 21), special)
    assert found.text.startswith("The next school day for Maya is today (Mon Dec 21)"), found.text
    assert "next break, Winter break (from about-me), starts Thu Dec 24; school reopens Tue Jan 5" in found.text
    assert "the bus comes at" in found.text or "school starts at" in found.text


def test_break_on_any_calendar_without_a_named_school_calendar(store, monkeypatch) -> None:
    from shield.ontology import school_days

    events = [
        _Doc("Winter Break - Schools Closed", "2026-12-23", "2027-01-04", calendar="Family"),
        _Doc("Holiday party", "2027-01-04", "2027-01-05", calendar="Work"),  # not a closure
        _Doc("Office holiday", "2027-01-05", "2027-01-06", calendar="Work", all_day=False),
    ]
    monkeypatch.setattr(school_days, "_read_calendar", lambda start, end: events)
    school_days.clear_cache()
    found = answer("When does Maya's school reopen after the break?", date(2026, 12, 24), store)
    school_days.clear_cache()
    assert "off for Winter Break - Schools Closed (from your calendar)" in found.text
    assert "reopens Mon Jan 4" in found.text and "Tip: name the school's calendar" in found.text


def test_reopen_goes_through_the_fast_path(special) -> None:
    """The areas answer runs first in Sam's fast path; it must not take this."""
    from unittest import mock

    from shield.agents import fast_path
    from shield.ontology import store as store_mod

    with mock.patch.object(store_mod, "get_store", return_value=special), \
         mock.patch("shield.ontology.live.refresh", return_value="unchanged"):
        found = fast_path.answer("When does Maya's school reopen after the break?", today=date(2026, 12, 24))
    assert found is not None and "reopens Tue Jan 5" in found.text, found
