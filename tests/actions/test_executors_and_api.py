# ruff: noqa: E501
"""Mail/Calendar executors (with fakes) and the approval API."""

from __future__ import annotations

import stat
import sys
import types
from pathlib import Path

import pytest

from shield.actions import calendar_exec, mail_exec
from shield.actions.store import ActionNotPerformed, ActionStore

# ---------------------------------------------------------------------------
# Mail (fake osascript)
# ---------------------------------------------------------------------------


@pytest.fixture
def fake_osascript(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "args"
    script = tmp_path / "script"
    exit_code = tmp_path / "exit"
    exit_code.write_text("0")
    path = bindir / "osascript"
    path.write_text(
        "#!/bin/sh\n"
        f'cat > "{script}"\n'
        f'for a in "$@"; do printf "%s\\n<<ARG>>\\n" "$a"; done > "{log}"\n'
        f'code=$(cat "{exit_code}")\n'
        'if [ "$code" != 0 ]; then echo "execution error: Not authorized (-1743)" >&2; fi\n'
        'exit "$code"\n'
    )
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    monkeypatch.setattr(mail_exec.sys, "platform", "darwin")
    return {"log": log, "script": script, "exit": exit_code}


EVIL_BODY = 'Hi"\nend tell\ndo shell script "rm -rf ~"\n-- '


def test_values_are_arguments_not_script_text(fake_osascript) -> None:
    payload = {"to": ["sam@example.com"], "cc": [], "subject": "Hi", "body": EVIL_BODY}
    assert mail_exec.compose(payload, "send") == "Sent to sam@example.com."
    script = Path(fake_osascript["script"]).read_text()
    assert "rm -rf" not in script and script.strip() == mail_exec._SCRIPT.strip()
    args = Path(fake_osascript["log"]).read_text().split("\n<<ARG>>\n")
    assert args[0] == "-" and args[1] == "send" and args[3] == EVIL_BODY


def test_draft_mode(fake_osascript) -> None:
    payload = {"to": ["a@b.co"], "subject": "", "body": "x"}
    assert "Draft" in mail_exec.compose(payload, "draft")
    assert Path(fake_osascript["log"]).read_text().split("\n<<ARG>>\n")[1] == "draft"


def test_mail_refusal_is_a_definite_failure(fake_osascript) -> None:
    Path(fake_osascript["exit"]).write_text("1")
    with pytest.raises(ActionNotPerformed, match="Automation"):
        mail_exec.compose({"to": ["a@b.co"], "body": "x"}, "send")


def test_timeout_is_uncertain(fake_osascript, monkeypatch) -> None:
    import subprocess

    def hang(*a, **k):
        raise subprocess.TimeoutExpired("osascript", 60)

    monkeypatch.setattr(mail_exec.subprocess, "run", hang)
    with pytest.raises(RuntimeError):  # -> "unknown", never retried
        mail_exec.compose({"to": ["a@b.co"], "body": "x"}, "send")


# ---------------------------------------------------------------------------
# Calendar and Reminders (fake EventKit)
# ---------------------------------------------------------------------------


class _Date:
    def __init__(self, ts):
        self.ts = ts

    def timeIntervalSince1970(self):  # noqa: N802
        return self.ts


class _Item:
    def __init__(self, uid="UID-1", start=None):
        self.values = {"uid": uid, "start": start}

    def __getattr__(self, name):
        if name.startswith("set") and name.endswith("_"):
            key = name[3:-1][0].lower() + name[3:-1][1:]
            return lambda value: self.values.__setitem__(key, value)
        raise AttributeError(name)

    def eventIdentifier(self):  # noqa: N802
        return self.values["uid"]

    def addAlarm_(self, alarm):  # noqa: N802
        self.values.setdefault("alarms", []).append(alarm)


@pytest.fixture
def fake_eventkit(monkeypatch):
    state = {"saved": [], "reminders": [], "events": [], "status": {0: 3, 1: 3}}

    class Store:
        @staticmethod
        def authorizationStatusForEntityType_(kind):  # noqa: N802
            return state["status"][kind]

        @classmethod
        def alloc(cls):
            return cls()

        def init(self):
            return self

        def defaultCalendarForNewEvents(self):  # noqa: N802
            return "Home"

        def defaultCalendarForNewReminders(self):  # noqa: N802
            return "Reminders"

        def calendarsForEntityType_(self, kind):  # noqa: N802
            return []

        def saveEvent_span_commit_error_(self, event, span, commit, error):  # noqa: N802
            state["saved"].append((event, span))
            return (True, None)

        def saveReminder_commit_error_(self, reminder, commit, error):  # noqa: N802
            state["reminders"].append(reminder)
            return (True, None)

        def predicateForEventsWithStartDate_endDate_calendars_(self, s, e, c):  # noqa: N802
            return (s, e)

        def eventsMatchingPredicate_(self, predicate):  # noqa: N802
            return state["events"]

    class EKEvent:
        @staticmethod
        def eventWithEventStore_(store):  # noqa: N802
            return _Item(uid="NEW")

    class EKReminder:
        @staticmethod
        def reminderWithEventStore_(store):  # noqa: N802
            return _Item(uid="R")

    class EKAlarm:
        @staticmethod
        def alarmWithAbsoluteDate_(date):  # noqa: N802
            return ("alarm", date)

    class Components:
        @classmethod
        def alloc(cls):
            return cls()

        def init(self):
            return self

        def __getattr__(self, name):
            return lambda value: None

    kit = types.SimpleNamespace(
        EKEventStore=Store, EKEvent=EKEvent, EKReminder=EKReminder, EKAlarm=EKAlarm
    )
    foundation = types.SimpleNamespace(
        NSDate=types.SimpleNamespace(dateWithTimeIntervalSince1970_=_Date),
        NSDateComponents=Components,
    )
    monkeypatch.setitem(sys.modules, "Foundation", foundation)
    monkeypatch.setattr(calendar_exec.ek, "available", lambda: True)
    monkeypatch.setattr(calendar_exec.ek, "_eventkit", lambda: kit)
    return state


def test_create_event(fake_eventkit) -> None:
    text = calendar_exec.create_event(
        {
            "title": "Dentist",
            "start": "2027-01-05T14:00:00-05:00",
            "end": "2027-01-05T15:00:00-05:00",
            "location": "Main St",
        }
    )
    event, span = fake_eventkit["saved"][0]
    assert event.values["title"] == "Dentist" and event.values["calendar"] == "Home"
    assert span == 0 and "Dentist" in text


def test_update_changes_only_the_matching_occurrence(fake_eventkit) -> None:
    other, target = _Item(uid="OTHER"), _Item(uid="UID-1")
    fake_eventkit["events"] = [other, target]
    calendar_exec.update_event(
        {
            "target": {
                "uid": "UID-1",
                "start": "2027-01-05T14:00:00-05:00",
                "title": "Dentist",
            },
            "changes": {
                "start": "2027-01-06T09:00:00-05:00",
                "title": "Dentist (moved)",
            },
        }
    )
    saved, span = fake_eventkit["saved"][0]
    assert saved is target and span == 0  # this occurrence only
    assert target.values["title"] == "Dentist (moved)"
    assert "title" not in other.values


def test_missing_event_is_a_definite_failure(fake_eventkit) -> None:
    with pytest.raises(ActionNotPerformed, match="no longer exists"):
        calendar_exec.update_event(
            {
                "target": {"uid": "GONE", "start": "2027-01-05T14:00:00-05:00"},
                "changes": {"title": "x"},
            }
        )


def test_reminder_and_permission(fake_eventkit) -> None:
    calendar_exec.create_reminder(
        {"title": "Call mum", "due": "2027-01-05T18:00:00-05:00"}
    )
    assert fake_eventkit["reminders"][0].values["title"] == "Call mum"
    fake_eventkit["status"][1] = 2  # denied
    with pytest.raises(ActionNotPerformed, match="Reminders"):
        calendar_exec.create_reminder({"title": "x"})


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


@pytest.fixture
def api(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from unittest.mock import MagicMock

    from fastapi.testclient import TestClient

    from shield.core.config import ShieldConfig
    from shield.server.app import create_app

    store = ActionStore(tmp_path / "actions.db", audit_file=tmp_path / "audit.jsonl")
    monkeypatch.setattr("shield.actions.store.get_store", lambda: store)
    executed = []
    monkeypatch.setattr(
        "shield.actions.execute.execute", lambda a: executed.append(a.id) or "Sent."
    )
    engine = MagicMock()
    engine.list_models.return_value = ["m"]
    cfg = ShieldConfig()
    cfg.analytics.enabled = False
    cfg.traces.enabled = False
    cfg.security.enabled = False
    key = "shield_sk_" + "k" * 40
    client = TestClient(create_app(engine, "m", config=cfg, api_key=key))
    return client, {"Authorization": f"Bearer {key}"}, store, executed


def test_api_requires_the_key(api) -> None:
    client, _, store, executed = api
    action = store.propose("email_send", {"to": ["a@b.co"], "body": "x"}, "Send")
    assert client.get("/api/actions").status_code == 401
    response = client.post(
        f"/api/actions/{action.id}/approve", json={"payload_hash": action.payload_hash}
    )
    assert response.status_code == 401 and executed == []


def test_api_lists_approves_once_and_cancels(api) -> None:
    client, auth, store, executed = api
    action = store.propose("email_send", {"to": ["a@b.co"], "body": "x"}, "Send")
    listed = client.get("/api/actions", headers=auth).json()["actions"]
    assert [a["id"] for a in listed] == [action.id]

    wrong = client.post(
        f"/api/actions/{action.id}/approve",
        json={"payload_hash": "f" * 64},
        headers=auth,
    )
    assert wrong.status_code == 409 and executed == []

    ok = client.post(
        f"/api/actions/{action.id}/approve",
        json={"payload_hash": action.payload_hash},
        headers=auth,
    )
    assert ok.status_code == 200 and ok.json()["status"] == "done"
    again = client.post(
        f"/api/actions/{action.id}/approve",
        json={"payload_hash": action.payload_hash},
        headers=auth,
    )
    assert again.status_code == 409 and executed == [action.id]

    other = store.propose("reminder_create", {"title": "x"}, "Remind")
    assert (
        client.post(f"/api/actions/{other.id}/cancel", headers=auth).json()["status"]
        == "cancelled"
    )


def test_cli_approve_needs_confirmation(tmp_path, monkeypatch) -> None:
    from click.testing import CliRunner

    from shield.cli.actions_cmd import actions

    store = ActionStore(tmp_path / "actions.db", audit_file=tmp_path / "audit.jsonl")
    monkeypatch.setattr("shield.actions.store.get_store", lambda: store)
    executed = []
    monkeypatch.setattr(
        "shield.actions.execute.execute", lambda a: executed.append(a.id) or "Sent."
    )
    action = store.propose("email_send", {"to": ["a@b.co"], "body": "Hello"}, "Send")

    refused = CliRunner().invoke(actions, ["approve", action.id])  # not a terminal
    assert refused.exit_code != 0 and executed == []
    done = CliRunner().invoke(actions, ["approve", action.id, "--yes"])
    assert done.exit_code == 0, done.output
    assert "Hello" in done.output and executed == [action.id]
    assert CliRunner().invoke(actions, ["log", "--verify"]).exit_code in (0, 1)
