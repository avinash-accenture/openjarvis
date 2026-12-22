# ruff: noqa: E501
"""Reversible masking for Life IOS. Placeholders only."""

from __future__ import annotations

import os
import stat

import pytest

from shield.lifeios import masking

ABOUT = """[me]
name = "Alex Example"

[[person]]
name = "Maya Q Example"
aliases = ["Maya"]
relation = "child_of me"

[[person]]
name = "Jordan Example"
relation = "spouse_of me"

[[school]]
name = "Lincoln Elementary"
relation = "Maya Q Example attends this"

[[fact]]
who = "Maya Q Example"
attribute = "allergy"
value = "peanuts"
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    from shield.ontology import live

    monkeypatch.setenv("SHIELD_HOME", str(tmp_path))
    (tmp_path / "about-me.toml").write_text(ABOUT)
    assert live.refresh(force=True, notify=False) == "loaded"
    return tmp_path


@pytest.fixture
def bare(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIELD_HOME", str(tmp_path))
    return tmp_path


def test_patterns_round_trip_without_about_me(bare):
    text = ("Card 4111 1111 1111 1111, call (732) 555-0142 or +44 20 7946 0958, "
            "email jo.example@mail.example.com, SSN 123-45-6789, account no. 0012 3456 789, "
            "IBAN GB82 WEST 1234 5698 7654 32. Order 2026-12-22, total $1,250.")
    out = masking.mask(text)
    for secret in ("4111", "555-0142", "7946", "jo.example", "123-45-6789", "0012 3456 789", "GB82"):
        assert secret not in out.text, secret
    assert "[card 1]" in out.text and "[email 1]" in out.text and "[ssn 1]" in out.text and "[iban 1]" in out.text
    assert out.text.count("[phone ") == 2 and "[account 1]" in out.text
    assert "2026-12-22" in out.text and "$1,250" in out.text  # dates and amounts stay
    assert out.leaks == [] and not out.blocked
    assert masking.unmask(out.text, out.map_id).text == text


def test_not_a_card_when_the_checksum_fails(bare):
    assert "[card" not in masking.mask("Tracking 4111 1111 1111 1112").text


def test_names_from_about_me_and_a_shared_map(home):
    first = masking.mask("Maya has a recital at Lincoln Elementary; Jordan is driving.")
    assert first.text == "[person 1] has a recital at [school 1]; [person 2] is driving."
    second = masking.mask("Remind Jordan and Maya Q Example about it.", first.map_id)
    assert second.text == "Remind [person 2] and [person 1] about it." and second.map_id == first.map_id
    assert masking.mask("I will pick up Maya.").text == "I will pick up [person 1]."  # new map, own numbering
    reply = "Suggest [Person 1] practises tonight; ask [person 2] to confirm with [school 1]. [person 9] too."
    back = masking.unmask(reply, first.map_id)
    assert back.text == "Suggest Maya practises tonight; ask Jordan to confirm with Lincoln Elementary. [person 9] too."
    assert back.restored == 3 and back.unknown == ["[person 9]"]


def test_labelled_values_are_masked(home):
    out = masking.mask("Maya is allergic to peanuts.")
    assert "peanuts" not in out.text and "Maya" not in out.text
    assert "health" in out.labels or "child" in out.labels


def test_a_never_label_blocks(home, monkeypatch):
    from shield.ontology import labels

    real = labels.defined

    def strict(store):
        out = real(store)
        for lab in out.values():
            if lab.name == "health":
                lab.cloud = "never"
        return out

    monkeypatch.setattr(labels, "defined", strict)
    out = masking.mask("Maya is allergic to peanuts.")
    assert out.blocked and out.text == ""


def test_maps_stay_private_and_expire(bare, monkeypatch):
    out = masking.mask("call 732-555-0142")
    db = bare / "lifeios" / "masks.db"
    assert stat.S_IMODE(os.stat(db).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(db.parent).st_mode) == 0o700
    assert masking.forget(out.map_id) and not masking.forget(out.map_id)
    with pytest.raises(KeyError):
        masking.unmask("[phone 1]", out.map_id)
    old = masking.mask("call 732-555-0142")
    monkeypatch.setattr(masking.time, "time", lambda: old_time + 8 * 86400)
    old_time = masking.TokenMap("x").created
    with pytest.raises(KeyError):
        masking.unmask("[phone 1]", old.map_id)


def test_routes(bare, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from shield.lifeios.routes import router

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    masked = client.post("/api/lifeios/mask", json={"text": "Email jo@mail.example.com"}).json()
    assert masked["text"] == "Email [email 1]" and masked["placeholders"] == {"email": 1}
    assert "jo@" not in str(masked)  # the map itself never comes back
    back = client.post("/api/lifeios/unmask", json={"text": "Wrote to [email 1].", "map_id": masked["map_id"]}).json()
    assert back == {"text": "Wrote to jo@mail.example.com.", "restored": 1, "unknown": []}
    assert client.post("/api/lifeios/unmask", json={"text": "x", "map_id": "m_nope"}).status_code == 404
    assert client.delete(f"/api/lifeios/mask/{masked['map_id']}").json() == {"deleted": True}
