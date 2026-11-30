"""The action store: approval binding, single execution, retries, audit."""

from __future__ import annotations

import threading
import time
from datetime import timedelta

import pytest

from shield.actions import audit
from shield.actions import store as store_mod
from shield.actions.store import ActionError, ActionNotPerformed, ActionStore

EMAIL = {"to": ["sam@example.com"], "cc": [], "subject": "Hi", "body": "Hello"}


@pytest.fixture
def store(tmp_path):
    s = ActionStore(tmp_path / "actions.db", audit_file=tmp_path / "audit.jsonl")
    yield s
    s.close()


def _propose(store, payload=EMAIL, kind="email_send"):
    return store.propose(kind, dict(payload), "Send email to sam@example.com")


def test_proposal_waits_and_identical_one_is_reused(store) -> None:
    first = _propose(store)
    assert first.status == "pending" and first.id.startswith("A")
    assert _propose(store).id == first.id
    other = _propose(store, {**EMAIL, "body": "Different"})
    assert other.id != first.id


def test_approval_runs_exactly_once(store) -> None:
    action = _propose(store)
    calls = []
    done = store.approve(
        action.id, action.payload_hash, lambda a: calls.append(a.id) or "Sent."
    )
    assert done.status == "done" and done.result == "Sent."
    with pytest.raises(ActionError, match="already done"):
        store.approve(action.id, action.payload_hash, lambda a: calls.append(a.id))
    assert calls == [action.id]


def test_concurrent_approvals_cannot_both_run(store) -> None:
    action = _propose(store)
    calls, errors = [], []

    def slow(a):
        calls.append(a.id)
        time.sleep(0.2)
        return "Sent."

    def tap():
        try:
            store.approve(action.id, action.payload_hash, slow)
        except ActionError as exc:
            errors.append(str(exc))

    threads = [threading.Thread(target=tap) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1 and len(errors) == 4


def test_approval_must_match_the_content_shown(store) -> None:
    action = _propose(store)
    with pytest.raises(ActionError, match="doesn't match"):
        store.approve(action.id, "0" * 64, lambda a: "x")
    assert store.get(action.id).status == "pending"


def test_cancelled_and_expired_actions_never_run(store, tmp_path) -> None:
    action = _propose(store)
    store.cancel(action.id)
    with pytest.raises(ActionError, match="cancelled"):
        store.approve(action.id, action.payload_hash, lambda a: "x")

    short = ActionStore(
        tmp_path / "short.db", audit_file=tmp_path / "a2.jsonl", expire_hours=0
    )
    old = _propose(short)
    with pytest.raises(ActionError):
        short.approve(old.id, old.payload_hash, lambda a: "x")
    assert short.get(old.id).status == "expired"


def test_definite_failure_can_be_retried(store) -> None:
    action = _propose(store)

    def refuse(a):
        raise ActionNotPerformed("Mail is not allowed")

    failed = store.approve(action.id, action.payload_hash, refuse)
    assert failed.status == "failed" and "not allowed" in failed.error
    retried = store.approve(action.id, action.payload_hash, lambda a: "Sent.")
    assert retried.status == "done" and retried.attempts == 2


def test_uncertain_failure_is_never_retried(store) -> None:
    action = _propose(store)

    def crash(a):
        raise RuntimeError("Mail did not answer in time")

    result = store.approve(action.id, action.payload_hash, crash)
    assert result.status == "unknown" and "may or may not" in result.error
    with pytest.raises(ActionError):
        store.approve(action.id, action.payload_hash, lambda a: "again")


def test_interrupted_execution_becomes_unknown(store) -> None:
    action = _propose(store)
    store._conn.execute(
        "UPDATE actions SET status = 'executing', decided_at = ? WHERE id = ?",
        (store_mod._iso(store_mod._now() - timedelta(minutes=30)), action.id),
    )
    assert store.get(action.id).status == "unknown"


def test_repeat_of_a_recent_action_is_flagged(store) -> None:
    action = _propose(store)
    store.approve(action.id, action.payload_hash, lambda a: "Sent.")
    again = _propose(store)
    assert again.id != action.id
    assert "already carried out" in again.warnings[0]


def test_audit_log_records_and_detects_tampering(store, tmp_path) -> None:
    action = _propose(store)
    store.approve(action.id, action.payload_hash, lambda a: "Sent.")
    path = tmp_path / "audit.jsonl"
    events = [e["event"] for e in audit.read(path)]
    assert events == ["proposed", "approved", "done"]
    assert "Hello" not in path.read_text()  # bodies stay out of the log
    assert audit.verify(path)[0] is True
    lines = path.read_text().splitlines()
    path.write_text(
        "\n".join([lines[0].replace("assistant", "user"), *lines[1:]]) + "\n"
    )
    ok, message = audit.verify(path)
    assert ok is False and "entry 1" in message
