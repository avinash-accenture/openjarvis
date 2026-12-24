# ruff: noqa: E501
"""Sam's records answers. Placeholders only."""

from __future__ import annotations

from datetime import date

import pytest

from shield.records import answers

TODAY = date(2026, 12, 24)
NUMBERS = ("Z1234567", "Y7654321")

ABOUT = '''[me]
name = "Alex Example"

[[person]]
name = "Jordan Example"
relation = "spouse_of me"
aliases = ["my wife", "Jo"]

[[person]]
name = "Maya Q Example"
relation = "child_of me"
aliases = ["my daughter", "Maya"]
'''


@pytest.fixture
def store(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    (home / "about-me.toml").write_text(ABOUT)
    monkeypatch.setenv("SHIELD_HOME", str(home))
    monkeypatch.setenv("SHIELD_RECORDS_DIR", str(tmp_path / "records"))
    monkeypatch.setenv("SHIELD_KEYFILE", str(tmp_path / "keys" / "master.key"))
    from shield.ontology import live
    from shield.ontology import store as ontology
    from shield.records import store as records_store
    from shield.security import master_key

    master_key._cache.clear()
    monkeypatch.setattr(records_store, "_store", None)
    monkeypatch.setattr(ontology, "_store", None)
    monkeypatch.setattr(live, "_last_stat", None)
    monkeypatch.setattr(live, "_last_check", 0.0)
    s = records_store.get_records()
    s.add("passport", whose="me", expires="2027-05-10", number=NUMBERS[0], notes="renew at the consulate")
    s.add("i94", whose="me", expires="2027-03-31")
    s.add("drivers_license", whose="me", expires="2029-01-20")
    s.add("passport", whose="Jordan Example", expires="2031-02-01", number=NUMBERS[1])
    s.add("passport", whose="Maya Q Example", expires="2028-08-15")
    yield s
    master_key._cache.clear()


def ask(store, q):
    found = answers.answer(q, TODAY, store)
    return (found.intent, found.text) if found else (None, "")


def test_expiry_by_person_alias_and_relation(store):
    intent, text = ask(store, "When does my passport expire?")
    assert intent == "records.expiry" and text.startswith("Your passport expires May 10, 2027") and "renewal" in text
    assert "Jordan Example's passport expires Feb 1, 2031" in ask(store, "when does my wife's passport expire")[1]
    assert "Jordan Example" in ask(store, "when does Jo's passport expire")[1]
    assert "Maya Q Example's passport" in ask(store, "is Maya's passport still valid?")[1]
    assert "attorney" in ask(store, "when is my I-94 valid until")[1]  # an extension, not a renewal
    intent, text = ask(store, "when does my wife's visa expire?")
    assert "I don't have Jordan Example's US visa stamp" in text and "shield records add us_visa" in text


def test_due_list_and_windows(store):
    intent, text = ask(store, "What documents expire in the next 6 months?")
    assert intent == "records.due" and text.index("I-94") < text.index("passport") and "Jordan" not in text
    assert ask(store, "which papers expire in the next 2 months?")[1].startswith("Nothing on file expires in the next 2 months. Next up: your I-94")
    intent, text = ask(store, "show Maya's documents")
    assert intent == "records.list" and "Maya Q Example has on file: Passport" in text and "Jordan" not in text
    intent, text = ask(store, "until when can we travel abroad?")
    assert intent == "records.windows" and "under 6 months left" in text and "Jordan Example can travel internationally" in text


def test_trips(store):
    intent, text = ask(store, "Can we travel to Canada in April?")
    assert intent == "records.trip" and "April 2027" in text
    assert "Note for everyone: No Canada visitor visa on file" in text and "Fine for Jordan Example, Maya Q Example" in text
    text = ask(store, "can I travel to India this summer?")[1]
    assert "Blocker for you: Passport expires May 10, 2027" in text and "Maya" not in text
    assert "look fine for Maya Q Example" in ask(store, "can my daughter travel to India in July")[1]
    assert ask(store, "are our papers OK for summer 2027?")[0] == "records.trip"
    text = ask(store, "can we fly to Florida over the winter holidays?")[1]
    assert "within the US" in text and "look fine" in text
    assert "within the US" in ask(store, "is my driver's license ok for a trip on May 3")[1]
    assert "Mar 20, 2027 to Mar 28, 2027:" in ask(store, "can we travel to Mexico from March 20 to March 28?")[1]
    assert "You didn't say when" in ask(store, "can we travel abroad?")[1]


def test_never_says_a_number(store):
    questions = ["what's my passport number?", "Jordan's passport number please", "what is the number on my passport",
                 "When does my passport expire?", "show my documents", "list our documents", "Can we travel to Canada in April?",
                 "until when can we travel abroad?", "what documents expire in the next 6 months?"]
    for q in questions:
        intent, text = ask(store, q)
        assert intent, q
        assert not any(n in text for n in NUMBERS) and "consulate" not in text, q
    intent, text = ask(store, "what's my passport number?")
    assert intent == "records.number" and "--reveal" in text


@pytest.mark.parametrize("q", [
    "add a reminder to renew the passport on January 5 at 9am", "find emails about the passport",
    "when does my visa card expire", "what's the weather in April", "do I have a trip next week",
    "what's on my calendar for the trip", "remind me to renew my license", "add passport photos to the costco list",
    "what is my business license number", "what's the ETA for the package", "how was your holiday",
])
def test_leaves_other_questions_alone(store, q):
    assert ask(store, q) == (None, "")


def test_nothing_without_records(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIELD_RECORDS_DIR", str(tmp_path / "none"))
    assert answers.answer("when does my passport expire?", TODAY) is None
    assert not (tmp_path / "none").exists()  # asking doesn't create the database
