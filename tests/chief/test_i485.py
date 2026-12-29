# ruff: noqa: E501
"""Green card filing: new checked rules, I-140 in records, the Visa Bulletin
chart USCIS designates, and the I-485 checklist. Placeholders; no network."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from shield.chief import bulletin, rules

FX = Path(__file__).parent / "fixtures"
CHARTS = (FX / "uscis_filing_charts.html").read_text()
JANUARY = (FX / "uscis_chart_january_2027.html").read_text()
REGS = (FX / "ecfr_8_green_card.txt").read_text()
CHECKLIST = (FX / "uscis_i485_checklist.txt").read_text()
EAD_TRAVEL = (FX / "ecfr_8_ead_travel.txt").read_text()
FORM_PAGES = (FX / "uscis_i485_i765.txt").read_text()


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIELD_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SHIELD_CHIEF_DIR", str(tmp_path / "chief"))
    monkeypatch.setenv("SHIELD_RECORDS_DIR", str(tmp_path / "records"))
    monkeypatch.setenv("SHIELD_KEYFILE", str(tmp_path / "keys" / "master.key"))
    monkeypatch.setenv("SHIELD_CHIEF_EMBED", "0")
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "about-me.toml").write_text('[me]\nname = "Alex Example"\n\n[[person]]\nname = "Jordan Example"\nrelation = "spouse_of me"\naliases = ["my wife"]\n')
    from shield.chief import kb
    from shield.records import store as records_store
    from shield.security import master_key

    master_key._cache.clear()
    monkeypatch.setattr(kb, "_kb", None)
    monkeypatch.setattr(records_store, "_store", None)
    yield tmp_path
    master_key._cache.clear()


def test_new_rules_verify_against_the_official_text():
    texts = {"ecfr-8-214.1": REGS, "ecfr-8-214.2": REGS, "ecfr-8-245.1": REGS, "ecfr-8-245.25": REGS,
             "uscis-filing-charts": bulletin._text(CHARTS), "uscis-i485-checklist": CHECKLIST,
             "ecfr-8-274a.12": EAD_TRAVEL, "ecfr-8-245.2": EAD_TRAVEL, "uscis-i485": FORM_PAGES, "uscis-i765": FORM_PAGES}
    for rid in ("us.h1b_grace", "us.h1b_portability", "us.i485_portability", "us.i485_when", "us.i485_checklist",
                "us.i485_ead", "us.i485_travel"):
        assert rules.check(rules.get(rid), texts)["status"] == "verified", rid
    assert rules.check(rules.get("us.h1b_grace"), {"ecfr-8-214.1": REGS.replace("60 consecutive days", "30 consecutive days")})["status"] == "changed"


@pytest.mark.parametrize("question, rule", [
    ("how long is the H-1B grace period if I get laid off?", "us.h1b_grace"),
    ("can I change jobs on H-1B before the new petition is approved?", "us.h1b_portability"),
    ("can I switch jobs after my I-485 has been pending 6 months?", "us.i485_portability"),
    ("do I need Supplement J?", "us.i485_portability"),
    ("is my priority date current?", "us.i485_when"),
    ("can I travel while my I-485 is pending?", "us.i485_travel"),
    ("do I need advance parole to visit India?", "us.i485_travel"),
    ("should I file the I-765 with my green card application?", "us.i485_ead"),
    ("can my wife get a work permit after we file the I-485?", "us.i485_ead"),
    ("can an H-4 spouse get an EAD?", "us.h4_ead"),
])
def test_questions_find_their_rule(question, rule):
    assert [r.id for r in rules.matching(question)] == [rule]


def test_reads_the_chart_uscis_designates():
    months = bulletin.designations(CHARTS)
    assert [(m["month"], m["chart"]) for m in months] == [("December 2026", "Dates for Filing"), ("January 2027", "Dates for Filing")]
    assert months[1]["url"].startswith("https://www.uscis.gov/green-card/")
    table = bulletin.employment_table(JANUARY)
    assert table["2nd"]["INDIA"] == "2015-01-15" and table["1st"]["ALL"] == "C" and table["3rd"]["CHINA"] == "2024-04-01"
    data = {"months": [dict(months[1], employment=table)]}
    on = lambda pd, cat="EB-2", where="India": bulletin.standing(data, cat, where, pd)[0].current  # noqa: E731
    assert on("2014-06-01") is True and on("2015-01-15") is False and on("2016-01-01") is False
    assert on("2026-01-01", "EB-2", "Canada") is True and on("2030-01-01", "EB-1", "Canada") is True


def test_i140_in_records_and_the_tracker(home):
    from shield.chief import i485
    from shield.chief.kb import get_kb
    from shield.records.store import RecordsError, get_records

    store = get_records()
    doc = store.add("i140", whose="me", category="eb2", priority_date="2014-06-01", country="India", issued="2016-02-01", number="IOE0000000000")
    assert (doc.category, doc.priority_date) == ("EB-2", "2014-06-01")
    with pytest.raises(RecordsError):
        store.add("i140", category="EB-9")
    store.add("passport", whose="me", expires="2031-03-01")
    store.add("passport", whose="Jordan Example", expires="2030-03-01")
    bulletin.save(get_kb(), {"checked_at": "2026-12-26", "months": [dict(bulletin.designations(CHARTS)[1], employment=bulletin.employment_table(JANUARY))]})
    lines = "\n".join(i485.when_lines(date(2026, 12, 26)))
    assert "You: EB-2, priority date 2014-06-01, chargeability India." in lines
    assert "January 2027, Dates for Filing chart (designated by USCIS): CURRENT" in lines
    store.set_checklist("me", "medical", "ready")
    store.set_checklist("Jordan Example", "prior_marriage", "not needed")
    rows = {(r["whose"], r["id"]): r["status"] for r in i485.checklist(date(2026, 12, 26))}
    assert rows[("me", "medical")] == "ready" and rows[("me", "photo_id")] == "on file" and rows[("me", "immigrant_category")] == "on file"
    assert rows[("Jordan Example", "principal_category")] == "on file" and rows[("Jordan Example", "prior_marriage")] == "not needed"
    assert ("me", "marriage_certificate") not in rows and ("Jordan Example", "supplement_j") not in rows
    assert i485.notify_if_current(date(2026, 12, 26)) == 1 and i485.notify_if_current(date(2026, 12, 27)) == 0


def test_old_records_databases_get_the_new_columns(home):
    import sqlite3

    from shield.records.store import RecordsStore

    path = home / "old" / "records.db"
    path.parent.mkdir()
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE documents (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, whose TEXT NOT NULL DEFAULT 'me', country TEXT NOT NULL DEFAULT '', label TEXT NOT NULL DEFAULT '', issued TEXT NOT NULL DEFAULT '', expires TEXT NOT NULL DEFAULT '', remind TEXT NOT NULL DEFAULT '6,3,1', number_enc TEXT NOT NULL DEFAULT '', notes_enc TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, updated TEXT NOT NULL)")
    con.execute("INSERT INTO documents (kind, created, updated) VALUES ('passport', 'x', 'x')")
    con.commit()
    con.close()
    store = RecordsStore(path)
    assert store.documents()[0].priority_date == ""
    assert store.update(1, category="EB-3").category == "EB-3"


def test_sam_answers_filing_questions(home):
    from shield.agents import fast_path
    from shield.records.store import get_records

    get_records().add("i140", whose="me", category="EB-2", priority_date="2014-06-01", country="India")
    found = fast_path.answer("when can I file my I-485?", today=date(2026, 12, 26))
    assert found.intent == "chief" and "Visa Bulletin hasn't been read on this Mac yet" in found.text
    docs = fast_path.answer("what documents do I need for the I-485?", today=date(2026, 12, 26))
    assert "Form I-693" in docs.text and "Mark items: shield chief i485 ready" in docs.text
    assert fast_path.answer("can I change jobs on H-1B before the new petition is approved?", today=date(2026, 12, 26)) is None or \
        fast_path.answer("can I change jobs on H-1B before the new petition is approved?", today=date(2026, 12, 26)).intent != "chief"


def test_us_citizen_child_is_not_an_applicant_or_a_visa_traveller(home):
    """A US-born child (US passport, OCI card with no expiry) never files an
    I-485 and needs no US visa, I-94 or Canada visa."""
    from shield.chief import i485
    from shield.records import answers
    from shield.records.rules import is_us_citizen, travel_windows, trip_check
    from shield.records.store import get_records

    store = get_records()
    store.add("i140", whose="me", category="EB-2", priority_date="2014-06-01", country="India")
    store.add("passport", whose="me", country="India", expires="2031-03-01")
    store.add("passport", whose="Jordan Example", country="India", expires="2030-03-01")
    store.add("passport", whose="Maya", country="USA", expires="2029-05-01")
    store.add("oci", whose="Maya", country="India")
    assert is_us_citizen(store.documents("Maya")) and not is_us_citizen(store.documents("me"))
    assert i485.people() == ["me", "Jordan Example"]
    assert "Not filing (US citizen): Maya." in "\n".join(i485.checklist_lines(date(2026, 12, 26)))
    store.set_checklist("Jordan Example", i485.APPLICANT, "not needed")
    assert i485.people() == ["me"]

    issues = trip_check(store, date(2027, 7, 1), date(2027, 7, 10), "canada", today=date(2026, 12, 26))
    assert not [i for i in issues if i.whose == "Maya"]
    assert [i for i in issues if i.whose == "me" and "Canada visitor visa" in i.text]
    w = travel_windows(store, date(2026, 12, 26))["Maya"]
    assert w["us_citizen"] and w["limited_by"].startswith("passport")
    canada = answers.answer("until when can we travel to Canada?", today=date(2026, 12, 26))
    assert "US citizen: no Canada visa or eTA, just the passport." in canada.text
    india = answers.answer("can we go to India from 2027-07-01 to 2027-07-20?", today=date(2026, 12, 26))
    assert "OCI card on file for Maya" in india.text


def test_i765_and_i131_on_the_checklist_and_in_trip_checks(home):
    """Work permit and advance parole filed with the I-485; a trip with the
    I-485 pending is flagged unless advance parole covers it."""
    from shield.chief import i485
    from shield.records.rules import trip_check
    from shield.records.store import get_records

    store = get_records()
    store.add("i140", whose="me", category="EB-2", priority_date="2014-06-01", country="India")
    store.add("passport", whose="me", expires="2031-03-01")
    store.add("passport", whose="Jordan Example", expires="2031-03-01")
    store.add("passport", whose="Maya", country="USA", expires="2031-03-01")
    rows = {(r["whose"], r["id"]): r for r in i485.checklist(date(2026, 12, 26))}
    for who in ("me", "Jordan Example"):
        assert rows[(who, "i765")]["optional"] and "(c)(9)" in rows[(who, "i765")]["text"]
        assert "item 5.A" in rows[(who, "i131")]["prepare"] and rows[(who, "i131")]["status"] == "todo"
    assert ("Maya", "i765") not in rows  # a US citizen files neither
    assert "Form I-131 for advance parole" in "\n".join(i485.checklist_lines(date(2026, 12, 26)))

    trip = dict(start=date(2027, 7, 1), end=date(2027, 7, 20), destination="India", today=date(2027, 3, 1))
    assert not [i for i in trip_check(store, **trip) if "I-485" in i.text]  # nothing filed yet
    store.add("i485", whose="me", issued="2027-02-01")
    store.add("i485", whose="Jordan Example", issued="2027-02-01")
    found = {i.whose: i for i in trip_check(store, **trip) if "I-485" in i.text}
    assert found["me"].level == "blocker" and "no advance parole on file" in found["me"].text and "245.2(a)(4)(ii)" in found["me"].text
    assert "Maya" not in found
    store.add("us_visa", whose="me", label="H-1B", expires="2028-01-01")
    short = store.add("advance_parole", whose="Jordan Example", expires="2027-07-10")
    found = {i.whose: i for i in trip_check(store, **trip) if "I-485" in i.text}
    assert found["me"].level == "warning" and "H-1/L-1" in found["me"].text  # valid H visa: the exception may apply
    assert found["Jordan Example"].level == "blocker" and "before you're back" in found["Jordan Example"].text
    store.remove(short.id)
    store.add("ead", whose="Jordan Example", label="combo card, serves as I-512 advance parole", expires="2028-02-01")
    found = {i.whose: i for i in trip_check(store, **trip) if "I-485" in i.text}
    assert found["Jordan Example"].level == "note" and "covers the trip" in found["Jordan Example"].text  # the combo card counts
    store.add("green_card", whose="me", expires="2037-01-01")
    assert "me" not in {i.whose for i in trip_check(store, **trip) if "I-485" in i.text}  # approved: nothing pending


def test_rules_for_ead_and_travel_answer(home):
    from shield.chief import rules as chief_rules

    text = chief_rules.describe(chief_rules.get("us.i485_travel"))
    assert "advance parole" in text and "H-1 or L-1" in text and "item 5.A" in text
    assert "(c)(9)" in chief_rules.describe(chief_rules.get("us.i485_ead"))
