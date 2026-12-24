# ruff: noqa: E501
"""The router's test set: realistic requests and the intent each should get.

Run ``uv run pytest tests/router -q``. A request that routes wrongly is either
a bug in a pattern or a new intent to add; GAPS lists the known ones.
"""

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import tomllib

from shield.router import INTENTS, classify

NOW = datetime(2026, 12, 16, 10, 0, tzinfo=ZoneInfo("America/New_York"))
CASES = tomllib.loads((Path(__file__).parent / "requests.toml").read_text())["cases"]
ALL = [(intent, text) for intent, texts in CASES.items() for text in texts]

#: Known misroutes: (text, what it should be, why it isn't yet).
GAPS: dict = {}


ABOUT = """
[me]
name = "Alex Example"
[[person]]
name = "Jordan"
relation = "spouse_of me"
role = "Pharmacist"
work_hours = { time = "09:00", days = "Mon-Fri", value = "9 to 5" }
[[person]]
name = "Maya"
relation = "child_of me"
allergy = "peanuts"
[[school]]
name = "Lincoln Elementary"
relation = "Maya attends this"
school_start = { time = "08:30", days = "Mon-Fri" }
[[fact]]
who = "Maya"
attribute = "bus_pickup"
time = "07:42"
days = "Mon-Fri"
[[responsibility]]
title = "Walk Maya to the bus"
owner = "me"
cadence = "weekdays"
time = "07:35"
"""


@pytest.fixture(autouse=True)
def seeded_about(tmp_path, monkeypatch):
    import shield.ontology.store as module
    from shield.ontology.importer import import_file
    from shield.ontology.store import OntologyStore

    store = OntologyStore(tmp_path / "ontology.db")
    (tmp_path / "about.toml").write_text(ABOUT)
    assert not import_file(tmp_path / "about.toml", store).errors
    monkeypatch.setattr(module, "get_store", lambda: store)
    yield store
    store.close()


@pytest.fixture(autouse=True)
def seeded_records(tmp_path, monkeypatch):
    """Placeholder documents, so every request also shows records doesn't
    take questions that aren't about documents."""
    monkeypatch.setenv("SHIELD_RECORDS_DIR", str(tmp_path / "records"))
    monkeypatch.setenv("SHIELD_KEYFILE", str(tmp_path / "keys" / "master.key"))
    from shield.records import store as records_store
    from shield.security import master_key

    master_key._cache.clear()
    monkeypatch.setattr(records_store, "_store", None)
    store = records_store.get_records()
    store.add("passport", whose="me", expires="2027-05-10")
    store.add("i94", whose="me", expires="2027-03-31")
    store.add("passport", whose="Maya", expires="2028-08-15")
    yield store
    store.close() if hasattr(store, "close") else None
    master_key._cache.clear()


@pytest.fixture(autouse=True)
def seeded_lists():
    from shield.lists import get_store

    store = get_store()
    for item in store.items():
        store.delete(item.id, "test")
    for name, things in {
        "Costco": ["milk", "rice"],
        "Trader Joe's": ["bananas"],
        "Patel Brothers": ["paneer", "curry leaves"],
        "Groceries": ["eggs"],
    }.items():
        store.add(name, things, "test")
    yield store


def test_set_is_big_enough_and_uses_real_intents() -> None:
    assert len(ALL) >= 190
    assert set(CASES) <= set(INTENTS)


@pytest.mark.parametrize("expected,text", ALL, ids=[t for _, t in ALL])
def test_route(expected: str, text: str) -> None:
    if text in GAPS:
        pytest.xfail(GAPS[text])
    route = classify(text, now=NOW)
    assert route.intent == expected, f"{text!r} -> {route.intent} {route.slots}"


def test_classify_changes_nothing(seeded_lists) -> None:
    before = seeded_lists.snapshot()
    for text in CASES["lists.add"] + CASES["lists.tick"] + CASES["lists.clear"]:
        classify(text, now=NOW)
    after = seeded_lists.snapshot()
    assert before["seq"] == after["seq"] and before["items"] == after["items"]


_SAME_DOMAIN = ["records.expiry", "records.due", "records.trip", "records.windows", "records.list", "records.number", "about.fact", "about.person", "about.today", "lists.show", "lists.add", "lists.tick", "lists.clear", "note.create",
                "note.search", "memory.remember", "memory.recall", "reminder.create",
                "calendar.create", "math"]


@pytest.mark.parametrize(
    "text", [t for i in _SAME_DOMAIN for t in CASES[i] if t not in GAPS]
)
def test_fast_path_agrees(text: str) -> None:
    """The real fast path answers in the domain the router predicted."""
    from shield.agents import fast_path
    from shield.router.taxonomy import FAST_PATH_LABELS

    route = classify(text, now=NOW)
    from shield.router.classify import _strip_address  # as the assistant does

    found = fast_path.answer(_strip_address(text), today=NOW.date(), now=NOW)
    assert found is not None, text
    assert FAST_PATH_LABELS.get(found.intent) == route.domain or found.intent == "error", (
        text, found.intent, route.intent, found.text[:120])
