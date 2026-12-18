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
    assert "PartnerName" not in template.read_text() and "ChildName" not in template.read_text()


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
