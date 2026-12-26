# ruff: noqa: E501
"""Records database (Layer 3): encrypted documents, renewals, trip checks. Placeholders only."""

from __future__ import annotations

import os
import sqlite3
import stat
from datetime import date

import pytest
from click.testing import CliRunner

from shield.records import rules
from shield.records.store import RecordsError, kind_of

NUMBER = "Z1234567"


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIELD_RECORDS_DIR", str(tmp_path / "records"))
    monkeypatch.setenv("SHIELD_RECORDS_KEYFILE", str(tmp_path / "records" / "key"))
    from shield.records import crypto
    from shield.records import store as store_mod

    crypto._cache.clear()
    monkeypatch.setattr(store_mod, "_store", None)
    return store_mod.get_records()


def test_numbers_are_encrypted_and_files_private(store):
    doc = store.add("passport", whose="Alex Example", country="India", expires="2029-03-31", number=NUMBER, notes="Renewal at the consulate")
    raw = store.path.read_bytes()
    assert NUMBER.encode() not in raw and b"consulate" not in raw
    assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(store.dir).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(store.dir / "key").st_mode) == 0o600
    assert NUMBER not in str(doc.to_dict()) and doc.has_number
    assert store.reveal(doc.id) == {"number": NUMBER, "notes": "Renewal at the consulate"}
    # a copied database without the key can't be read
    row = sqlite3.connect(store.path).execute("SELECT number_enc FROM documents").fetchone()[0]
    assert row.startswith("v1:")
    actions = [r["action"] for r in store.changes()]
    assert actions == ["reveal", "add"]
    assert all(NUMBER not in r["what"] for r in store.changes())


def test_moving_a_ciphertext_to_another_row_fails(store):
    a = store.add("passport", number="A111111")
    b = store.add("us_visa", number="B222222")
    sealed = store._conn.execute("SELECT number_enc FROM documents WHERE id = ?", (a.id,)).fetchone()[0]
    store._conn.execute("UPDATE documents SET number_enc = ? WHERE id = ?", (sealed, b.id))
    with pytest.raises(Exception):
        store.reveal(b.id)


def test_kinds_dates_and_edits(store):
    assert kind_of("I-94") == "i94" and kind_of("driver's license") == "drivers_license" and kind_of("Canada visa") == "canada_visa"
    with pytest.raises(RecordsError, match="Unknown kind"):
        store.add("library card")
    with pytest.raises(RecordsError, match="date like"):
        store.add("passport", expires="03/31/2029")
    doc = store.add("drivers_license", whose="Jordan Example", country="NJ", expires="2027-08-15")
    doc = store.update(doc.id, expires="2031-08-15", remind="3,1", number="D9999")
    assert doc.expires == "2031-08-15" and doc.remind == "3,1" and store.reveal(doc.id)["number"] == "D9999"
    with pytest.raises(RecordsError, match="Can't change"):
        store.update(doc.id, colour="blue")
    store.remove(doc.id)
    assert store.documents() == []


def test_due_and_renewal_reminders(store):
    today = date(2027, 1, 10)
    passport = store.add("passport", whose="me", expires="2027-07-01")  # ~6 months away
    late = store.add("i94", whose="me", expires="2027-02-20")  # added late: 6 weeks left
    store.add("drivers_license", whose="me", expires="2030-01-01")
    assert [d.document.id for d in rules.due(store, today)] == [late.id, passport.id]
    first = rules.reminders_due(store, today)
    assert {(d.id, m) for d, m in first} == {(passport.id, 6), (late.id, 3)}  # one each: the nearest passed threshold
    for d, m in first:
        store.mark_reminded(d, m)
    assert rules.reminders_due(store, today) == []
    assert rules.reminders_due(store, date(2027, 1, 20)) == [(store.get(late.id), 1)]
    store.mark_reminded(store.get(late.id), 1)
    expired = rules.reminders_due(store, date(2027, 2, 21))
    assert expired == [(store.get(late.id), 0)]
    store.mark_reminded(store.get(late.id), 0)
    assert rules.reminders_due(store, date(2027, 4, 1)) == [(store.get(passport.id), 3)]
    store.mark_reminded(store.get(passport.id), 3)
    # renewing (a new expiry) starts the reminders again
    store.update(passport.id, expires="2037-07-01")
    assert all(d.id != passport.id for d, _ in rules.reminders_due(store, date(2027, 4, 2)))


def test_check_reminders_sends_nothing_identifying(store, monkeypatch):
    sent = []
    from shield.push import devices, notify

    monkeypatch.setattr(devices, "devices", lambda: [{"id": "x"}])
    monkeypatch.setattr(notify, "send_all", lambda message, **kw: sent.append(message))
    store.add("passport", whose="Maya Q Example", expires="2027-07-01", number=NUMBER)
    rules.check_reminders(store, date(2027, 1, 10))
    assert len(sent) == 1 and "6 months" in sent[0]["body"]
    assert "Maya" not in str(sent) and NUMBER not in str(sent) and "assport" not in str(sent)
    rules.check_reminders(store, date(2027, 1, 11))
    assert len(sent) == 1  # once per threshold


def test_trip_checks(store):
    today = date(2027, 1, 10)
    store.add("passport", whose="Alex Example", expires="2027-09-30")
    store.add("us_visa", whose="Alex Example", expires="2027-04-15")
    store.add("canada_visa", whose="Alex Example", expires="2027-04-14")
    store.add("passport", whose="Maya Q Example", expires="2031-01-01")
    issues = rules.trip_check(store, date(2027, 4, 10), date(2027, 4, 18), "Canada", today=today)
    text = [(i.whose, i.level, i.text.split(" ")[0]) for i in issues]
    assert ("Alex Example", "blocker", "Canada") in text  # visa ends during the trip
    assert ("Alex Example", "warning", "Passport") in text  # under 6 months after
    assert ("Alex Example", "warning", "US") in text  # stamp before return
    assert ("Maya Q Example", "note", "No") in text  # no Canada visa on file
    assert rules.trip_check(store, date(2027, 3, 1), date(2027, 3, 5), "", ["Maya Q Example"], today=today) == []  # passport is valid ID
    assert rules.trip_check(store, date(2027, 3, 1), date(2027, 3, 5), "", ["Jordan Example"], today=today)[0].text == "Nothing on file in records."
    with pytest.raises(ValueError):
        rules.trip_check(store, date(2027, 3, 5), date(2027, 3, 1))


def test_travel_windows(store):
    store.add("passport", whose="Alex Example", expires="2028-06-30")
    store.add("us_visa", whose="Alex Example", expires="2027-10-01")
    store.add("canada_visa", whose="Alex Example", expires="2027-08-01")
    store.add("drivers_license", whose="Jordan Example", expires="2030-01-01")
    w = rules.travel_windows(store, date(2027, 1, 10))
    assert w["Alex Example"] == {"international_until": "2027-10-01", "limited_by": "US visa stamp", "ok_now": True,
                                 "canada_until": "2027-08-01", "canada_limited_by": "Canada visitor visa", "canada_avr": False,
                                 "canada_visa_on_file": True, "mexico_until": "2027-10-01", "mexico_limited_by": "US visa stamp"}
    assert w["Jordan Example"]["limited_by"] == "no passport on file"


def test_masking_hides_record_numbers(store, tmp_path, monkeypatch):
    monkeypatch.setenv("SHIELD_HOME", str(tmp_path / "home"))
    store.add("passport", number=NUMBER)
    from shield.lifeios.masking import mask

    out = mask(f"Passport {NUMBER.lower()} for the form", store=None)
    assert NUMBER.lower() not in out.text and "[document number 1]" in out.text


def test_api_never_returns_numbers(store):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from shield.server.records_routes import router

    store.add("passport", whose="Alex Example", expires="2027-09-30", number=NUMBER, notes="secret note")
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    for url in ("/api/records/documents", "/api/records/due?months=12", "/api/records/windows",
                "/api/records/trip?start=2027-04-10&end=2027-04-18&to=India"):
        body = client.get(url)
        assert body.status_code == 200, url
        assert NUMBER not in body.text and "secret note" not in body.text, url
    assert client.get("/api/records/trip?start=2027-04-18&end=2027-04-10").status_code == 422
    assert client.get("/api/records/trip?start=2027-04-10&end=2027-04-18&to=India").json()["ok"] is not None


ABOUT = """[me]
name = "Alex Example"

[[person]]
name = "Jordan Example"
aliases = ["Jo"]
relation = "spouse_of me"

[[person]]
name = "Maya Q Example"
aliases = ["Maya"]
relation = "child_of me"
"""


@pytest.fixture
def about(tmp_path, monkeypatch):
    from shield.ontology import live

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("SHIELD_HOME", str(home))
    (home / "about-me.toml").write_text(ABOUT)
    assert live.refresh(force=True, notify=False) == "loaded"


def test_cli(store, about):
    from shield.cli.records_cmd import records

    runner = CliRunner()
    out = runner.invoke(records, ["add", "passport", "--whose", "me", "--expires", "2027-07-01"], input=f"{NUMBER}\n\n")
    assert out.exit_code == 0, out.output
    assert NUMBER not in out.output
    assert NUMBER not in runner.invoke(records, ["list"]).output
    assert NUMBER in runner.invoke(records, ["show", "1", "--reveal"]).output
    assert "Passport (me)" in runner.invoke(records, ["due", "--months", "12"]).output
    assert "Records:" in runner.invoke(records, ["status"]).output


def test_add_asks_whose_it_is(store, about):
    from shield.cli.records_cmd import records

    runner = CliRunner()
    # no --whose: a numbered list from about-me; 2 = the first person after "me"
    out = runner.invoke(records, ["add", "passport", "--expires", "2030-01-01"], input="2\n\n\n")
    assert out.exit_code == 0, out.output
    assert "1. me" in out.output and "2. Jordan Example" in out.output and "3. Maya Q Example" in out.output
    assert store.documents()[0].whose == "Jordan Example"
    # an alias is stored as the about-me name; "me" stays "me"
    runner.invoke(records, ["add", "us_visa", "--whose", "Jo", "--expires", "2028-01-01"], input="\n\n")
    runner.invoke(records, ["add", "passport", "--expires", "2031-01-01"], input="me\n\n\n")
    assert sorted((d.kind, d.whose) for d in store.documents()) == [
        ("passport", "Jordan Example"), ("passport", "me"), ("us_visa", "Jordan Example")]
    # a second passport for the same person needs a yes
    out = runner.invoke(records, ["add", "passport", "--whose", "Jordan Example"], input="n\n")
    assert out.exit_code != 0 and "already has Passport" in out.output and "edit" in out.output
    assert len(store.documents()) == 3
    # a name that isn't in about-me needs a yes
    out = runner.invoke(records, ["add", "passport", "--whose", "Sam Nobody"], input="n\n")
    assert out.exit_code != 0 and "isn't anyone in about-me" in out.output
    # edit whose= resolves the same way
    me_passport = next(d for d in store.documents() if d.whose == "me")
    assert runner.invoke(records, ["edit", str(me_passport.id), "whose=Maya"]).exit_code == 0
    assert store.get(me_passport.id).whose == "Maya Q Example"
