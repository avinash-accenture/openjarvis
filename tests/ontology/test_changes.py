# ruff: noqa: E501
"""About-me changes said out loud: understood, proposed, written only on
approval (checked, backed up), and picked up straight away. Placeholders."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from shield.ontology import changes, live, school_days

TODAY = date(2026, 12, 21)  # a Monday

ABOUT = """
[me]
name = "Alex Example"

[[person]]
name = "Maya Q Example"
relation = "child_of me"
diet = "Vegetarian"

[[school]]
name = "Lincoln Elementary"
relation = "Maya Q Example attends this"
school_end = { time = "15:10", days = "Mon-Fri" }
early_dismissal = "-2h"

[[organization]]
name = "Sunrise Dance Studio"

[[fact]]
who = "Maya Q Example"
attribute = "bus_dropoff"
time = "15:35"
days = "Mon-Fri"

[[responsibility]]
title = "Drive Maya to dance class"
owner = "me"
cadence = "weekly"
days = "Sun"
time = "11:00"
place = "Sunrise Dance Studio"
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIELD_HOME", str(tmp_path))
    monkeypatch.setattr(school_days, "_read_calendar", lambda s, e: [])
    school_days.clear_cache()
    (tmp_path / "about-me.toml").write_text(ABOUT)
    assert live.refresh(force=True, notify=False) == "loaded"
    yield tmp_path
    school_days.clear_cache()


def _store():
    from shield.ontology.store import get_store

    return get_store()


@pytest.mark.parametrize("said,description,lines", [
    ("No school on Jan 8", "No school for Maya Q Example on Fri Jan 8", ['date = "2027-01-08"', "no_school = true"]),
    ("Maya has no school from Jan 4 to Jan 6", "No school for Maya Q Example from Mon Jan 4 to Wed Jan 6", ['to = "2027-01-06"']),
    ("Wednesday is a half day", "Half day for Maya Q Example on Wed Dec 23: school and the afternoon bus 2h earlier", ['bus_dropoff = "-2h"', 'school_end = "-2h"']),
    ("Maya's afternoon bus is 20 minutes late all next week", "Maya Q Example's afternoon bus 20 minutes late from Mon Dec 28 to Fri Jan 1", ['bus_dropoff = "+20m"']),
    ("Maya's afternoon bus is twenty minutes late tomorrow.", "Maya Q Example's afternoon bus 20 minutes late on Tue Dec 22", ['bus_dropoff = "+20m"']),
    ("The afternoon bus for Maya is running late by half an hour tomorrow", "Maya Q Example's afternoon bus 30 minutes late on Tue Dec 22", ['bus_dropoff = "+30m"']),
    ("no school on January the eighth", "No school for Maya Q Example on Fri Jan 8", ['date = "2027-01-08"']),
    ("Sam, remember that Maya's teacher is Ms. Lee", "Maya Q Example's teacher: Ms. Lee", ['attribute = "teacher"', 'value = "Ms. Lee"']),
    ("Maya is allergic to kiwi", "Maya Q Example's allergy: kiwi", ['attribute = "allergy"']),
])
def test_sentences_become_additions(home, said, description, lines):
    found = changes.parse(said, TODAY, _store())
    assert found is not None and found.description == description
    for line in lines:
        assert line in found.block
    assert changes.check(found.block, TODAY) == []


@pytest.mark.parametrize("said,reply", [
    ("the bus is 10 minutes late tomorrow", "Which bus"),
    ("Maya's diet is vegan", "Change it there"),
    ("dance class moved to Saturdays", 'change "Drive Maya to dance class" in about-me.toml (line'),
    ("Maya's bus is now at 7:50", "change the bus time"),
    ("the bus is super late, ugh", "I couldn't read that change"),
])
def test_what_it_wont_guess(home, said, reply):
    found = changes.parse(said, TODAY, _store())
    assert found is not None and not found.block and reply in found.reply


@pytest.mark.parametrize("said", ["is there school on Friday?", "when is Maya's bus?", "I bought milk", "remember that the wifi code is on the fridge", ""])
def test_leaves_other_things_alone(home, said):
    assert changes.parse(said, TODAY, _store()) is None


def test_approve_writes_backs_up_and_reloads(home):
    from shield.actions.execute import execute
    from shield.actions.store import get_store as actions
    from shield.agents.fast_path import answer
    from shield.ontology.answers import answer as about

    now = datetime(2026, 12, 21, 9, 0, tzinfo=ZoneInfo("America/New_York"))
    reply = answer("Maya's afternoon bus is 20 minutes late tomorrow", today=TODAY, now=now)
    assert reply is not None and reply.intent == "about" and "once you approve it" in reply.text
    before = (home / "about-me.toml").read_text()
    [pending] = actions().list(["pending"])
    assert pending.kind == "about_change" and not pending.warnings
    assert (home / "about-me.toml").read_text() == before  # nothing written yet

    done = actions().approve(pending.id, pending.payload_hash, execute)
    assert done.status == "done" and "Added to about-me.toml" in done.result
    text = (home / "about-me.toml").read_text()
    assert text.startswith(before.rstrip("\n")) and "# Added by Sam on" in text and 'bus_dropoff = "+20m"' in text
    [backup] = list((home / "backups").glob("about-me-*.toml"))
    assert backup.read_text() == before and backup.stat().st_mode & 0o777 == 0o600
    found = about("when is Maya's bus tomorrow?", TODAY)
    assert found is not None and "3:55 PM" in found.text


def test_never_from_email(home, monkeypatch):
    from shield.actions import context
    from shield.agents.fast_path import _about_change_answer

    class Turn:
        read_email = True

    monkeypatch.setattr(context, "current_turn", lambda: Turn())
    assert _about_change_answer("No school on Jan 8", TODAY) is None


def test_router_sees_it_without_proposing(home):
    from shield.actions.store import get_store as actions
    from shield.router import classify

    now = datetime(2026, 12, 21, 9, 0, tzinfo=ZoneInfo("America/New_York"))
    assert classify("No school on Jan 8", now=now).intent == "about.change"
    assert classify("is there school on Jan 8?", now=now).intent != "about.change"
    assert actions().list(["pending"]) == []


# -- undo and tidy-up --------------------------------------------------------------


def _say_and_approve(text, now=None):
    from shield.actions.execute import execute
    from shield.actions.store import get_store as actions
    from shield.agents.fast_path import answer

    now = now or datetime(2026, 12, 21, 9, 0, tzinfo=ZoneInfo("America/New_York"))
    reply = answer(text, today=now.date(), now=now)
    assert reply is not None and "once you approve it" in reply.text, reply
    [pending] = actions().list(["pending"])
    return actions().approve(pending.id, pending.payload_hash, execute), reply


def test_bus_on_time_after_all_takes_sams_entry_out(home):
    from shield.ontology.answers import answer as about

    original = (home / "about-me.toml").read_text()
    _say_and_approve("Maya's afternoon bus is 20 minutes late tomorrow")
    assert "3:55 PM" in about("when is Maya's bus tomorrow?", TODAY).text

    change = changes.parse("Maya's bus is on time tomorrow after all", TODAY, _store())
    assert change is not None and change.remove.startswith("# Added by Sam on")
    assert change.description == "Remove Afternoon bus 20 min late for Maya Q Example on Tue Dec 22"
    done, reply = _say_and_approve("Maya's bus is on time tomorrow after all")
    assert "take this out of about-me.toml" in reply.text
    assert done.status == "done" and done.result.startswith("Removed from about-me.toml")
    assert (home / "about-me.toml").read_text() == original  # exactly as before
    assert "3:35 PM" in about("when is Maya's bus tomorrow?", TODAY).text


def test_school_after_all_and_not_a_half_day(home):
    _say_and_approve("No school on Jan 8")
    _say_and_approve("Wednesday is a half day")
    assert "No school" in changes.parse("Maya has school on Jan 8 after all", TODAY, _store()).description
    assert "Half day" in changes.parse("Wednesday is not a half day", TODAY, _store()).description
    reply = changes.parse("there is school on Jan 15 after all", TODAY, _store()).reply
    assert "I didn't add a day off" in reply


def test_undo_that_and_cancel_that(home):
    from shield.actions.store import get_store as actions
    from shield.agents.fast_path import answer

    now = datetime(2026, 12, 21, 9, 0, tzinfo=ZoneInfo("America/New_York"))
    before = (home / "about-me.toml").read_text()
    answer("Maya's teacher is Ms. Lee", today=TODAY, now=now)
    reply = answer("cancel that", today=TODAY, now=now)  # still waiting: just cancelled
    assert reply.text.startswith("Cancelled: Maya Q Example's teacher: Ms. Lee") and actions().list(["pending"]) == []
    assert (home / "about-me.toml").read_text() == before

    _say_and_approve("Maya's teacher is Ms. Lee")
    done, reply = _say_and_approve("undo that")  # already written: proposed for approval
    assert "Maya Q Example's teacher: Ms. Lee" in reply.text
    assert (home / "about-me.toml").read_text() == before


def test_removal_refuses_an_entry_edited_since(home):
    from shield.actions.execute import execute
    from shield.actions.store import get_store as actions
    from shield.agents.fast_path import answer

    _say_and_approve("No school on Jan 8")
    now = datetime(2026, 12, 21, 9, 0, tzinfo=ZoneInfo("America/New_York"))
    answer("undo that", today=TODAY, now=now)
    path = home / "about-me.toml"
    path.write_text(path.read_text().replace('name = "No school"', 'name = "Snow day"'))
    [pending] = actions().list(["pending"])
    failed = actions().approve(pending.id, pending.payload_hash, execute)
    assert failed.status == "failed" and "isn't there any more" in failed.error
    assert 'name = "Snow day"' in path.read_text()


def test_tidy_takes_out_only_sams_past_special_days(home):
    path = home / "about-me.toml"
    path.write_text(path.read_text() + '\n[[special_day]]\ndate = "2026-11-02"\nname = "Teacher day"\nwho = "Maya Q Example"\nno_school = true\n')
    _say_and_approve("No school on Jan 8")
    _say_and_approve("Maya's teacher is Ms. Lee")
    with_ours = path.read_text()
    old = with_ours.replace('date = "2027-01-08"', 'date = "2026-12-01"')
    path.write_text(old)

    preview = changes.tidy(TODAY, dry_run=True)
    assert [b.first for b in preview.removed] == ["2026-12-01"] and path.read_text() == old
    assert preview.yours == ["Teacher day (2026-11-02)"]

    done = changes.tidy(TODAY)
    text = path.read_text()
    assert done.backup and '"2026-12-01"' not in text
    assert 'date = "2026-11-02"' in text and 'value = "Ms. Lee"' in text  # yours, and facts, stay
    assert changes.tidy(TODAY).removed == []
