# ruff: noqa: E501
"""about-me.toml is picked up on save; a broken save keeps the last good
version; unanswered questions become suggestions. Placeholder names."""

import os
from datetime import date

import pytest
from click.testing import CliRunner

from shield.ontology import live
from shield.ontology.answers import answer

BASE = """
[me]
name = "Alex Example"

[[person]]
name = "Maya"
relation = "child_of me"
aliases = ["my daughter"]
"""
WED = date(2026, 12, 16)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIELD_HOME", str(tmp_path))
    monkeypatch.setattr(live, "_last_stat", None)
    monkeypatch.setattr(live, "_last_check", 0.0)
    monkeypatch.setattr(live, "CHECK_EVERY_SECONDS", 0.0)
    return tmp_path


def _save(home, text):
    path = home / "about-me.toml"
    path.write_text(text)
    # A new mtime even within the same clock tick.
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))


def test_edits_are_picked_up_without_importing(home):
    _save(home, BASE)
    assert answer("who is Maya's teacher?", WED).text.startswith("I don't have Maya's teacher yet")
    _save(home, BASE + '\n[[fact]]\nwho = "Maya"\nattribute = "teacher"\nvalue = "Ms. Rivera"\n')
    assert answer("who is Maya's teacher?", WED).text == "Maya's teacher: Ms. Rivera."
    assert live.read_state()["loaded"]
    assert oct(live.state_path().stat().st_mode)[-3:] == "600"


def test_a_broken_save_keeps_the_last_good_version(home, monkeypatch):
    sent = []
    monkeypatch.setattr(live, "_notify_mistake", lambda errors: sent.append(errors))
    _save(home, BASE + '\n[[fact]]\nwho = "Maya"\nattribute = "teacher"\nvalue = "Ms. Rivera"\n')
    assert live.refresh() == "loaded"
    _save(home, BASE + '\n[[fact]]\nwho = "Maya"\nattribute = "teachr"\nvalue = "Ms. Lee"\n')
    assert live.refresh() == "error"
    assert answer("who is Maya's teacher?", WED).text == "Maya's teacher: Ms. Rivera."  # still the old one
    assert "'teachr' isn't in the vocabulary" in live.read_state()["errors"][0]
    assert live.refresh(force=True) == "error"
    assert len(sent) == 1  # one notification per version of the file
    out = CliRunner().invoke(__import__("shield.cli.about_cmd", fromlist=["about"]).about, ["status"]).output
    assert "has a mistake, so the previous version is still in use" in out
    _save(home, BASE + '\n[[fact]]\nwho = "Maya"\nattribute = "teacher"\nvalue = "Ms. Lee"\n')
    assert live.refresh() == "loaded"
    assert answer("who is Maya's teacher?", WED).text == "Maya's teacher: Ms. Lee."
    assert "errors" not in live.read_state()


def test_unchanged_file_is_not_reloaded(home, monkeypatch):
    _save(home, BASE)
    assert live.refresh() == "loaded"
    calls = []
    monkeypatch.setattr("shield.ontology.importer.import_file", lambda *a, **k: calls.append(1))
    assert live.refresh() == "current"
    assert live.refresh(force=True) == "current"  # same contents: no import
    assert calls == []


def test_gaps_suggest_what_to_add_and_clear_when_filled(home):
    from shield.cli.about_cmd import about

    _save(home, BASE)
    for q in ("who is Maya's teacher?", "who's my daughter's teacher?", "what's Maya's shoe size?"):
        answer(q, WED)
    found = live.gaps()
    assert [(g["who"], g["attribute"], g["count"]) for g in found] == [("Maya", "teacher", 2), ("Maya", "size", 1)]
    out = CliRunner().invoke(about, ["gaps"]).output
    assert '2x  Maya: teacher' in out and 'attribute = "teacher"' in out
    _save(home, BASE + '\n[[fact]]\nwho = "Maya"\nattribute = "teacher"\nvalue = "Ms. Rivera"\n')
    answer("who is Maya's teacher?", WED)
    assert [g["attribute"] for g in live.gaps()] == ["size"]


def test_the_template_answers_day_to_day_questions(tmp_path):
    from pathlib import Path

    from shield.ontology.importer import import_file
    from shield.ontology.store import OntologyStore

    template = Path(__file__).parents[2] / "src" / "shield" / "ontology" / "about-me.example.toml"
    s = OntologyStore(tmp_path / "o.db")
    result = import_file(template, s)
    assert not result.errors, result.errors
    sun, wed = date(2026, 12, 20), date(2026, 12, 23)
    for question, day, expected in [
        ("what's my wife handling today?", wed, "Today Partner Name is handling:\n- 7:00 AM: Pack Child Name's lunch"),
        ("what am I handling today?", sun, "Today you're handling:\n- 8:00 PM: Take the recycling out"),
        ("what am I handling today?", date(2026, 12, 27), "Today you're handling:\n- 8:00 PM: Take the trash out"),
        ("who are Child Name's emergency contacts?", wed, "Child Name's emergency contact: Grandparent Name, 555-0103; Neighbour Name, 555-0104."),
        ("who can pick up the kid?", wed, "Child Name's allowed pickups: Your Name; Partner Name; Grandparent Name."),
        ("is my wife vegetarian?", wed, "Partner Name's diet: Vegetarian"),
        ("when is the bus home today?", wed, "Child Name's afternoon bus today: 3:35 PM"),
    ]:
        found = answer(question, day, s)
        assert found is not None and found.text.startswith(expected), (question, found)
    # Recycling is every other Sunday.
    assert "recycling" not in answer("what am I handling today?", date(2026, 12, 27), s).text


def test_biweekly_needs_a_start_date(tmp_path):
    from shield.ontology.store import OntologyError, OntologyStore

    s = OntologyStore(tmp_path / "o.db")
    with pytest.raises(OntologyError, match="biweekly needs due"):
        s.responsibility("Recycling", cadence="biweekly")


def test_marked_loaded_but_empty_table_is_loaded_again(tmp_path, monkeypatch):
    from shield.ontology import live
    from shield.ontology.importer import about_path
    from shield.ontology.store import get_store

    monkeypatch.setenv("SHIELD_HOME", str(tmp_path))
    about_path().write_text('[me]\nname = "Alex Example"\n')
    live.mark_loaded(about_path().read_bytes())  # says loaded, but ontology.db is new and empty
    assert not get_store().entities()
    assert live.refresh(force=True, notify=False) == "loaded"
    assert [e.name for e in get_store().entities()] == ["Alex Example"]


def test_a_failed_version_is_retried_after_the_vocabulary_changes(tmp_path, monkeypatch):
    from shield.ontology import live
    from shield.ontology.importer import about_path
    from shield.ontology.store import get_store

    monkeypatch.setenv("SHIELD_HOME", str(tmp_path))
    about_path().write_text('[me]\nname = "Alex Example"\nfavourite_colour = "green"\n')
    assert live.refresh(force=True, notify=False) == "error"  # not a known word
    assert live.refresh(force=True, notify=False) == "error"  # same file, same words: not retried
    (tmp_path / "vocabulary.toml").write_text('[attributes]\nfavourite_colour = "A colour they like"\n')
    assert live.refresh(force=True, notify=False) == "loaded"  # the word is known now
    assert [e.name for e in get_store().entities()] == ["Alex Example"]
