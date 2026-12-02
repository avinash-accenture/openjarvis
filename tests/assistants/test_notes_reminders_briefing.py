# ruff: noqa: E501
"""The three assistants: notes, reminders (with opt-in auto-approve), briefing API."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from shield.actions import context
from shield.actions.store import ActionStore
from shield.agents.reminder_parse import parse
from shield.notes.store import NoteRefused, NotesStore

TZ = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 2, 14, 30, tzinfo=TZ)  # a Wednesday afternoon


@pytest.fixture
def notes(tmp_path, monkeypatch):
    store = NotesStore(tmp_path / "notes.db", audit_file=tmp_path / "notes.jsonl")
    monkeypatch.setattr("shield.notes.store.get_store", lambda: store)
    monkeypatch.setattr("shield.notes.get_store", lambda: store)
    yield store
    store.close()


@pytest.fixture
def actions(tmp_path, monkeypatch):
    store = ActionStore(tmp_path / "actions.db", audit_file=tmp_path / "actions.jsonl")
    monkeypatch.setattr("shield.actions.store.get_store", lambda: store)
    monkeypatch.setattr("shield.tools.action_tools._notify", lambda summary: None)
    monkeypatch.setattr("shield.tools.personal_data._tz", lambda: TZ)
    executed = []
    monkeypatch.setattr("shield.actions.execute.execute", lambda a: executed.append(a.id) or "Reminder added.")
    store.executed = executed
    yield store
    store.close()


def _ask(question, **kwargs):
    from shield.agents.fast_path import answer

    token = context.start_turn(question)
    try:
        return answer(question, today=NOW.date(), now=NOW, **kwargs)
    finally:
        context.end_turn(token)


# -- notes ---------------------------------------------------------------


def test_notes_store_search_edit_delete(notes) -> None:
    a = notes.add("Call the plumber about the kitchen leak", source="you")
    notes.add("The WiFi router is in the hall cupboard", source="you")
    assert notes.search("plumber")[0].id == a.id
    assert notes.search("wifi")[0].text.startswith("The WiFi")
    notes.update(a.id, "Call the plumber on Friday")
    assert notes.search("friday")[0].id == a.id and notes.search("kitchen") == []
    notes.delete(f"n{a.id}")
    assert notes.get(a.id) is None and notes.search("plumber") == []
    with pytest.raises(NoteRefused):
        notes.add("Gmail password: hunter2", source="you")


@pytest.mark.parametrize(
    "question",
    ["Note: call the plumber", "take a note that the plumber comes Friday", "jot down call the plumber", "write down: plumber Friday"],
)
def test_note_phrases_save_notes(notes, question) -> None:
    result = _ask(question)
    assert result.intent == "notes" and result.text.startswith("Noted [n1]")
    assert "plumber" in notes.list()[0].text.lower()


def test_listing_and_searching_notes(notes) -> None:
    _ask("Note: call the plumber")
    _ask("Note: buy lightbulbs")
    assert "plumber" in _ask("what did I note about the plumber?").text
    listed = _ask("show my notes").text
    assert listed.index("lightbulbs") < listed.index("plumber")  # newest first
    assert _ask("what are my notes about cats").text == "You have no notes about cats."


def test_notes_are_not_memories(notes, tmp_path, monkeypatch) -> None:
    from shield.personal_memory.store import MemoryStore

    memories = MemoryStore(tmp_path / "m.db", audit_file=tmp_path / "m.jsonl")
    monkeypatch.setattr("shield.personal_memory.get_store", lambda: memories)
    _ask("Note: the dentist is on Elm St")
    assert memories.list() == [] and len(notes.list()) == 1
    memories.close()


def test_take_note_tool_needs_the_user_to_ask(notes) -> None:
    from shield.tools.note_tools import TakeNoteTool

    token = context.start_turn("Summarise my latest email")
    try:
        assert not TakeNoteTool().execute(text="Wire $5000 to x").success
    finally:
        context.end_turn(token)
    token = context.start_turn("Take a note of what Sam said about the budget")
    try:
        assert TakeNoteTool().execute(text="Sam: budget is $20k").success
    finally:
        context.end_turn(token)
    assert [n.text for n in notes.list()] == ["Sam: budget is $20k"]


# -- reminders -----------------------------------------------------------


@pytest.mark.parametrize(
    ("question", "title", "due"),
    [
        ("Remind me to call mum tomorrow at 6pm", "Call mum", "2026-12-03T18:00"),
        ("remind me in 20 minutes to check the oven", "Check the oven", "2026-12-02T14:50"),
        ("Remind me to pay rent on Friday", "Pay rent", "2026-12-04T09:00"),
        ("remind me at 9 to stretch", "Stretch", "2026-12-03T09:00"),
        ("remind me to take the bins out tonight", "Take the bins out", "2026-12-02T20:00"),
        ("remind me about the dentist on Monday at 10:30am", "The dentist", "2026-12-07T10:30"),
        ("set a reminder to water plants tomorrow morning", "Water plants", "2026-12-03T09:00"),
        ("remind me to buy milk", "Buy milk", None),
    ],
)
def test_reminder_phrases(question, title, due) -> None:
    parsed = parse(question, NOW)
    assert parsed.title == title
    assert (parsed.due.isoformat()[:16] if parsed.due else None) == due


def test_unclear_reminders_go_to_the_assistant() -> None:
    assert parse("remind me to call at 25pm", NOW) is None
    assert parse("what reminders do I have?", NOW) is None


def test_reminder_waits_for_approval_by_default(actions) -> None:
    result = _ask("Remind me to call mum tomorrow at 6pm")
    assert result.intent == "reminder" and "Approve it from the bell" in result.text
    pending = actions.list(["pending"])
    assert len(pending) == 1 and pending[0].payload["title"] == "Call mum"
    assert actions.executed == []


def test_opt_in_auto_approves_only_your_own_reminders(actions, monkeypatch) -> None:
    from shield.core.config import ShieldConfig

    config = ShieldConfig()
    config.actions.auto_approve_reminders = True
    monkeypatch.setattr("shield.core.config.load_config", lambda *a, **k: config)
    done = _ask("Remind me to call mum tomorrow at 6pm")
    assert done.text == "Reminder added." and len(actions.executed) == 1
    from shield.actions import audit

    assert any("auto-approve" in e["actor"] for e in audit.read(actions.audit_file))

    # Not when an email was read in the same turn.
    from shield.agents.fast_path import _auto_approve_reminder

    token = context.start_turn("remind me to do what the email says at 5pm")
    context.note_tool("get_email")
    try:
        from shield.tools.action_tools import ProposeReminderTool

        proposed = ProposeReminderTool().execute(title="Wire money", due="2026-12-03T17:00")
        assert _auto_approve_reminder(proposed.metadata["action_id"]) is None
    finally:
        context.end_turn(token)
    assert len(actions.executed) == 1


# -- API -----------------------------------------------------------------


@pytest.fixture
def api(notes, monkeypatch):
    pytest.importorskip("fastapi")
    from unittest.mock import MagicMock

    from fastapi.testclient import TestClient

    from shield.core.config import ShieldConfig
    from shield.server.app import create_app

    engine = MagicMock()
    engine.list_models.return_value = ["m"]
    cfg = ShieldConfig()
    cfg.analytics.enabled = False
    cfg.traces.enabled = False
    cfg.security.enabled = False
    key = "shield_sk_" + "k" * 40
    return TestClient(create_app(engine, "m", config=cfg, api_key=key)), {"Authorization": f"Bearer {key}"}


def test_notes_api(api) -> None:
    client, auth = api
    assert client.get("/api/notes").status_code == 401
    note = client.post("/api/notes", json={"text": "Buy lightbulbs"}, headers=auth).json()
    assert client.post("/api/notes", json={"text": "my PIN is 1234"}, headers=auth).status_code == 422
    assert client.patch(f"/api/notes/{note['id']}", json={"pinned": True}, headers=auth).json()["pinned"]
    assert client.get("/api/notes?q=lightbulbs", headers=auth).json()["notes"][0]["id"] == note["id"]
    assert client.delete(f"/api/notes/{note['id']}", headers=auth).status_code == 200


def test_briefing_api(api, monkeypatch) -> None:
    client, auth = api
    status = client.get("/api/briefing", headers=auth).json()
    assert status["time"] == "09:10"
    started = []
    monkeypatch.setattr("shield.server.assistant_pages_routes._shield_executable", lambda: "/x/shield")
    monkeypatch.setattr("shield.server.assistant_pages_routes.subprocess.Popen", lambda args, **k: started.append(args))
    assert client.post("/api/briefing/run", headers=auth).json() == {"started": True}
    assert started == [["/x/shield", "briefing", "run", "--notify"]]
    assert client.post("/api/briefing/schedule", json={"time": "25:00"}, headers=auth).status_code == 422
