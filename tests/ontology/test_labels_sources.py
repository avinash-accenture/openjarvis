# ruff: noqa: E501
"""Sensitivity labels and sources: what's private and where it may appear;
where each answer came from. Placeholders only."""

import json
import sqlite3
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from shield.ontology import labels, live, school_days, sources

TODAY = date(2026, 12, 21)  # a Monday
NOW = datetime(2026, 12, 21, 9, 0, tzinfo=ZoneInfo("America/New_York"))

ABOUT = """[me]
name = "Alex Example"

[[person]]
name = "Jordan Example"
relation = "spouse_of me"

[[person]]
name = "Maya Q Example"
relation = "child_of me"
allergy = "Kiwi"

[[person]]
name = "Pat Elder"
relation = "Jordan Example child_of this"

[[school]]
name = "Lincoln Elementary"
relation = "Maya Q Example attends this"

[[place]]
name = "Oak St stop"
address = "12 Oak St, Springfield"

[[fact]]
who = "Maya Q Example"
attribute = "bus_dropoff"
time = "15:35"
days = "Mon-Fri"
place = "Oak St stop"

# Added by Sam on 2026-12-20 (you approved it)
[[special_day]]
date = "2026-12-22"
name = "Afternoon bus 20 min late"
who = "Maya Q Example"
bus_dropoff = "+20m"
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIELD_HOME", str(tmp_path))
    monkeypatch.setattr(school_days, "_read_calendar", lambda s, e: [])
    school_days.clear_cache()
    sources.forget()
    (tmp_path / "about-me.toml").write_text(ABOUT)
    assert live.refresh(force=True, notify=False) == "loaded"
    yield tmp_path
    sources.forget()


def _store():
    from shield.ontology.store import get_store

    return get_store()


def _line(home, text):
    return next(n for n, line in enumerate((home / "about-me.toml").read_text().splitlines(), 1) if line.strip() == text)


# -- sources -----------------------------------------------------------------------


def test_every_entry_knows_its_line_and_who_wrote_it(home):
    store = _store()
    maya = store.resolve("Maya Q Example")
    [usual] = store.facts(maya, "bus_dropoff")
    assert (usual.line, usual.by) == (_line(home, "[[fact]]"), "you")
    [late] = [f for f in store.dated_facts(maya, TODAY, date(2026, 12, 31)) if f.attribute == "bus_dropoff"]
    assert (late.line, late.by) == (_line(home, "[[special_day]]"), "sam:2026-12-20")
    [allergy] = store.facts(maya, "allergy")
    assert allergy.line == _line(home, 'allergy = "Kiwi"')
    assert store.entity_source(maya) == (_line(home, 'name = "Maya Q Example"') - 1, "you")


def test_where_did_you_get_that(home):
    from shield.agents.fast_path import answer

    reply = answer("when is Maya's afternoon bus tomorrow?", today=TODAY, now=NOW)
    assert "3:55 PM" in reply.text
    cited = answer("where did you get that?", today=TODAY, now=NOW).text
    assert cited.startswith("My answer to \u201cwhen is Maya's afternoon bus tomorrow?\u201d came from about-me.toml:")
    assert f"- line {_line(home, '[[fact]]')}: Maya Q Example's bus dropoff (you wrote it)" in cited
    assert (f"- line {_line(home, '[[special_day]]')}: Afternoon bus 20 min late for Maya Q Example on Tue Dec 22 "
            "(added by Sam on Sun Dec 20, you approved it)") in cited


def test_sources_with_nothing_recent(home):
    from shield.agents.fast_path import answer

    assert "haven't answered anything from about-me.toml" in answer("how do you know that?", today=TODAY, now=NOW).text


def test_older_store_gets_the_new_columns_and_is_reloaded(home):
    store = _store()
    db = store.db_path
    store.close()
    conn = sqlite3.connect(db)
    for table in ("entities", "relations", "facts", "responsibilities"):
        conn.execute(f"ALTER TABLE {table} DROP COLUMN line")
        conn.execute(f"ALTER TABLE {table} DROP COLUMN added_by")
    conn.commit()
    conn.close()
    state = json.loads(live.state_path().read_text())
    state.pop("format")
    live.state_path().write_text(json.dumps(state))
    import shield.ontology.store as store_module

    store_module._store = None
    assert live.refresh(force=True, notify=False) == "loaded"  # an older import: loaded again
    maya = _store().resolve("Maya Q Example")
    assert _store().facts(maya, "bus_dropoff")[0].line == _line(home, "[[fact]]")


# -- labels ------------------------------------------------------------------------


def test_labels_follow_relations_types_and_attributes(home):
    store = _store()
    got = {e.name: labels.entity_labels(store, e) for e in store.entities()}
    assert got["Maya Q Example"] == {"people", "child"}
    assert got["Jordan Example"] == {"people"}
    assert got["Pat Elder"] == {"people"}  # Jordan's parent's child is Jordan, not yours: not "child"
    assert got["Lincoln Elementary"] == {"child"}
    assert got["Oak St stop"] == {"location"}
    assert labels.problems(store) == []


def test_lock_screen_masks_or_hides(home):
    show = labels.mask("Bus drop-off for Maya at 3:35 PM at Oak St stop", purpose="lock_screen")
    assert show.text == "Bus drop-off for your child at 3:35 PM at the usual spot" and not show.blocked
    assert labels.mask("Call Jordan Example", purpose="lock_screen").text == "Call Jordan Example"
    assert labels.mask("Meet at 12 Oak St, Springfield", purpose="lock_screen").text == "Meet at [address]"
    hidden = labels.mask("Maya's allergy: Kiwi", purpose="lock_screen")
    assert hidden.blocked and hidden.text == "Open SHIELD to see it."
    assert labels.mask("Maya is allergic to something new", purpose="lock_screen").blocked  # a word, about a person
    assert not labels.mask("Add 'Dentist' to your calendar", purpose="lock_screen").blocked  # a word alone
    assert labels.for_lock_screen("Reminder", "Pack Maya's Kiwi-free lunch") == ["SHIELD", "Open SHIELD to see it."]


def test_export_and_cloud_use_numbered_placeholders(home):
    found = labels.mask("Ask Jordan Example if Maya Q Example can go; Maya's at Lincoln Elementary. Alex Example will drive.",
                        purpose="cloud")
    assert found.text == "Ask [person 1] if [person 2] can go; [person 2]'s at [school 1]. [me] will drive."
    assert found.mapping == {"[person 1]": "Jordan Example", "[person 2]": "Maya Q Example", "[school 1]": "Lincoln Elementary", "[me]": "Alex Example"}
    assert not found.blocked
    never = labels.mask("Is Maya allergic to Kiwi?", purpose="cloud")
    assert never.blocked and "health" in never.labels and never.text == "Is [person 1] allergic to [allergy 1]?"


def test_your_vocabulary_can_change_a_rule(home):
    (home / "vocabulary.toml").write_text('[labels.health]\nlock_screen = "mask"\n')
    import shield.ontology.store as store_module

    store_module._store = None
    assert labels.mask("Maya's allergy: Kiwi", purpose="lock_screen").text == "your child's allergy: [allergy]"


def test_push_notifications_go_through_the_labels(home, monkeypatch):
    from shield.push import devices, notify

    sent = []
    monkeypatch.setattr(devices, "devices", lambda: [{"id": "d1"}])
    monkeypatch.setattr(devices, "signing_key", lambda: "key")
    monkeypatch.setattr(devices, "mark", lambda *a, **k: None)
    import shield.push.webpush as webpush

    monkeypatch.setattr(webpush, "send", lambda device, message, key, **kw: (sent.append(message), (201, ""))[1])
    notify.send_all({"title": "Reminder", "body": "Bus drop-off for Maya at 3:35 PM"})
    assert sent[-1]["body"] == "Bus drop-off for your child at 3:35 PM"


def test_router_misses_are_masked_unless_asked(home):
    from click.testing import CliRunner

    from shield.cli.router_cmd import router
    from shield.router import trace

    trace.record(source="app", text="Can Maya Q Example go to Lincoln Elementary early?", route=None, answered_by="model", ms=21000)
    out = CliRunner().invoke(router, ["misses"]).output
    assert "Can [person 1] go to [school 1] early?" in out and "Maya" not in out.replace("[person 1]", "")
    assert "Maya Q Example" in CliRunner().invoke(router, ["misses", "--show-names"]).output


def test_about_labels_command(home):
    from click.testing import CliRunner

    from shield.cli.about_cmd import about

    out = CliRunner().invoke(about, ["labels"]).output
    assert "child: About a child" in out and "people and places: Maya Q Example, Lincoln Elementary" in out.replace("Lincoln Elementary, Maya Q Example", "Maya Q Example, Lincoln Elementary")
    assert "health:" in out and "lock screen: hide" in out and "values: allergy" in out


def test_pronouns_are_never_masked(home):
    from shield.ontology.store import get_store

    store = get_store()
    store.alias(store.me(), "me")
    assert labels.mask("tell me about Alex Example", purpose="export").text == "tell me about [me]"
