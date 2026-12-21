"""SQLite store of proposed actions and their lifecycle.

States::

    pending ──approve──► executing ──► done
       │                     │   └──► failed ──approve again──► executing
       │                     └──(interrupted)──► unknown   (never retried)
       ├──cancel──► cancelled
       └──(time)──► expired

Only :meth:`ActionStore.approve` moves an action out of ``pending`` or
``failed`` toward execution, and it does so with one conditional UPDATE, so
two approvals (a double tap, two devices, a retried request) cannot both
execute it.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from shield.actions import audit
from shield.core.paths import get_config_dir

PENDING = "pending"
EXECUTING = "executing"
DONE = "done"
FAILED = "failed"
CANCELLED = "cancelled"
EXPIRED = "expired"
UNKNOWN = "unknown"
OPEN_STATES = (PENDING, FAILED)

#: An action still "executing" after this long was interrupted.
_STALE_EXECUTION = timedelta(minutes=10)
#: A completed action with the same content this recently is flagged.
_RECENT_DUPLICATE = timedelta(hours=1)

KIND_LABELS = {
    "email_draft": "Email draft",
    "email_send": "Send email",
    "calendar_create": "New calendar event",
    "calendar_update": "Change calendar event",
    "reminder_create": "New reminder",
    "about_change": "Add to about-me",
}


class ActionError(Exception):
    """An approval or cancellation that is not allowed in the current state."""


class ActionNotPerformed(Exception):
    """The executor is sure nothing happened, so the user may try again."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def content_hash(kind: str, payload: Dict[str, Any]) -> str:
    canonical = json.dumps(
        {"kind": kind, "payload": payload},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class Action:
    id: str
    kind: str
    summary: str
    payload: Dict[str, Any]
    payload_hash: str
    status: str
    created_at: str
    expires_at: str
    warnings: List[str] = field(default_factory=list)
    provenance: Dict[str, Any] = field(default_factory=dict)
    decided_at: str = ""
    finished_at: str = ""
    result: str = ""
    error: str = ""
    attempts: int = 0

    @property
    def label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "summary": self.summary,
            "payload": self.payload,
            "payload_hash": self.payload_hash,
            "status": self.status,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "warnings": self.warnings,
            "provenance": self.provenance,
            "decided_at": self.decided_at,
            "finished_at": self.finished_at,
            "result": self.result,
            "error": self.error,
            "attempts": self.attempts,
        }


_SCHEMA = """
CREATE TABLE IF NOT EXISTS actions (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    summary TEXT NOT NULL,
    payload TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    warnings TEXT NOT NULL DEFAULT '[]',
    provenance TEXT NOT NULL DEFAULT '{}',
    decided_at TEXT NOT NULL DEFAULT '',
    finished_at TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS actions_status ON actions(status);
CREATE INDEX IF NOT EXISTS actions_hash ON actions(payload_hash);
"""

_COLUMNS = (
    "id, kind, summary, payload, payload_hash, status, created_at, expires_at, "
    "warnings, provenance, decided_at, finished_at, result, error, attempts"
)


def _row_to_action(row: sqlite3.Row) -> Action:
    return Action(
        id=row["id"],
        kind=row["kind"],
        summary=row["summary"],
        payload=json.loads(row["payload"]),
        payload_hash=row["payload_hash"],
        status=row["status"],
        created_at=row["created_at"],
        expires_at=row["expires_at"],
        warnings=json.loads(row["warnings"] or "[]"),
        provenance=json.loads(row["provenance"] or "{}"),
        decided_at=row["decided_at"],
        finished_at=row["finished_at"],
        result=row["result"],
        error=row["error"],
        attempts=int(row["attempts"]),
    )


class ActionStore:
    def __init__(
        self,
        db_path: Optional[Path] = None,
        audit_file: Optional[Path] = None,
        expire_hours: float = 24.0,
    ) -> None:
        self.db_path = Path(db_path or get_config_dir() / "actions.db")
        self.audit_file = audit_file
        self.expire_hours = float(expire_hours)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        new_file = not self.db_path.exists()
        self._conn = sqlite3.connect(
            str(self.db_path), check_same_thread=False, isolation_level=None
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(_SCHEMA)
        if new_file:
            os.chmod(self.db_path, 0o600)
        # The server's threads share this one connection; every use of it
        # goes through this re-entrant lock.
        self._lock = threading.RLock()
        with self._lock:
            self._sweep()

    # -- reading ----------------------------------------------------------

    def get(self, action_id: str) -> Optional[Action]:
        with self._lock:
            self._sweep()
            row = self._conn.execute(
                f"SELECT {_COLUMNS} FROM actions WHERE id = ?",
                (_normalize_id(action_id),),
            ).fetchone()
        return _row_to_action(row) if row else None

    def list(
        self, statuses: Optional[List[str]] = None, limit: int = 50
    ) -> List[Action]:
        with self._lock:
            self._sweep()
            if statuses:
                marks = ",".join("?" * len(statuses))
                rows = self._conn.execute(
                    f"SELECT {_COLUMNS} FROM actions WHERE status IN ({marks}) "
                    "ORDER BY created_at DESC LIMIT ?",
                    (*statuses, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    f"SELECT {_COLUMNS} FROM actions ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [_row_to_action(row) for row in rows]

    # -- proposing --------------------------------------------------------

    def propose(
        self,
        kind: str,
        payload: Dict[str, Any],
        summary: str,
        warnings: Optional[List[str]] = None,
        provenance: Optional[Dict[str, Any]] = None,
    ) -> Action:
        """Store a proposal. An identical pending proposal is reused."""
        digest = content_hash(kind, payload)
        warnings = list(warnings or [])
        with self._lock:
            self._sweep()
            existing = self._conn.execute(
                f"SELECT {_COLUMNS} FROM actions WHERE payload_hash = ? "
                "AND status = ? ORDER BY created_at DESC LIMIT 1",
                (digest, PENDING),
            ).fetchone()
            if existing:
                return _row_to_action(existing)
            recent = self._conn.execute(
                "SELECT finished_at FROM actions WHERE payload_hash = ? "
                "AND status IN (?, ?) AND finished_at >= ?",
                (digest, DONE, UNKNOWN, _iso(_now() - _RECENT_DUPLICATE)),
            ).fetchone()
            if recent:
                warnings.insert(
                    0,
                    "An identical action was already carried out in the last "
                    "hour. Approving this would do it again.",
                )
            now = _now()
            action = Action(
                id=_new_id(),
                kind=kind,
                summary=summary,
                payload=payload,
                payload_hash=digest,
                status=PENDING,
                created_at=_iso(now),
                expires_at=_iso(now + timedelta(hours=self.expire_hours)),
                warnings=warnings,
                provenance=provenance or {},
            )
            self._conn.execute(
                f"INSERT INTO actions ({_COLUMNS}) VALUES "
                "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', '', '', 0)",
                (
                    action.id,
                    kind,
                    summary,
                    json.dumps(payload, ensure_ascii=False, sort_keys=True),
                    digest,
                    PENDING,
                    action.created_at,
                    action.expires_at,
                    json.dumps(warnings, ensure_ascii=False),
                    json.dumps(action.provenance, ensure_ascii=False),
                ),
            )
        self._audit(
            action.id,
            "proposed",
            "assistant",
            {"kind": kind, "summary": summary, "hash": digest, "warnings": warnings},
        )
        try:
            from shield.push.notify import approval_waiting

            approval_waiting(action)
        except Exception:  # noqa: BLE001 - a notification never blocks a proposal
            pass
        return action

    # -- deciding ---------------------------------------------------------

    def approve(
        self,
        action_id: str,
        payload_hash: str,
        execute: Callable[[Action], str],
        actor: str = "user",
    ) -> Action:
        """Approve exactly the proposal shown, then execute it once."""
        action_id = _normalize_id(action_id)
        from shield.lifeios import protected_window

        window = protected_window.status()
        if window.active:
            reason = (
                f"Life IOS protected window is active ({window.reason}); "
                "approve after it ends."
            )
            self._audit(action_id, "approval_refused", actor, {"reason": reason})
            raise ActionError(reason)
        with self._lock:
            self._sweep()
            claimed = self._conn.execute(
                "UPDATE actions SET status = ?, decided_at = ?, "
                "attempts = attempts + 1, error = '' "
                "WHERE id = ? AND payload_hash = ? AND status IN (?, ?) "
                "AND expires_at > ?",
                (
                    EXECUTING,
                    _iso(_now()),
                    action_id,
                    payload_hash,
                    *OPEN_STATES,
                    _iso(_now()),
                ),
            ).rowcount
        if claimed != 1:
            current = self.get(action_id)
            reason = _refusal(current, payload_hash)
            self._audit(action_id, "approval_refused", actor, {"reason": reason})
            raise ActionError(reason)

        action = self.get(action_id)
        assert action is not None
        self._audit(action_id, "approved", actor, {"hash": payload_hash})
        try:
            result = execute(action)
        except ActionNotPerformed as exc:
            return self._finish(action_id, FAILED, error=str(exc), actor=actor)
        except Exception as exc:  # noqa: BLE001 - we cannot tell what happened
            return self._finish(
                action_id,
                UNKNOWN,
                error=(
                    f"{type(exc).__name__}: {exc}. It may or may not have "
                    "happened; check before trying again."
                ),
                actor=actor,
            )
        return self._finish(action_id, DONE, result=str(result or "Done."), actor=actor)

    def cancel(self, action_id: str, actor: str = "user") -> Action:
        action_id = _normalize_id(action_id)
        with self._lock:
            changed = self._conn.execute(
                "UPDATE actions SET status = ?, decided_at = ? "
                "WHERE id = ? AND status IN (?, ?)",
                (CANCELLED, _iso(_now()), action_id, *OPEN_STATES),
            ).rowcount
        current = self.get(action_id)
        if changed != 1:
            if current is None:
                raise ActionError("No such action.")
            raise ActionError(
                f"This action is {current.status}; it can't be cancelled."
            )
        self._audit(action_id, "cancelled", actor, {})
        assert current is not None
        return current

    # -- internals --------------------------------------------------------

    def _finish(
        self,
        action_id: str,
        status: str,
        *,
        result: str = "",
        error: str = "",
        actor: str,
    ) -> Action:
        with self._lock:
            self._conn.execute(
                "UPDATE actions SET status = ?, finished_at = ?, result = ?, "
                "error = ? WHERE id = ? AND status = ?",
                (status, _iso(_now()), result, error, action_id, EXECUTING),
            )
        self._audit(
            action_id, status, "system", {"result": result[:300], "error": error[:300]}
        )
        action = self.get(action_id)
        assert action is not None
        return action

    def _sweep(self) -> None:
        now = _now()
        expired = self._conn.execute(
            "SELECT id FROM actions WHERE status = ? AND expires_at <= ?",
            (PENDING, _iso(now)),
        ).fetchall()
        for row in expired:
            if self._conn.execute(
                "UPDATE actions SET status = ? WHERE id = ? AND status = ?",
                (EXPIRED, row["id"], PENDING),
            ).rowcount:
                self._audit(row["id"], "expired", "system", {})
        stale = self._conn.execute(
            "SELECT id FROM actions WHERE status = ? AND decided_at <= ?",
            (EXECUTING, _iso(now - _STALE_EXECUTION)),
        ).fetchall()
        for row in stale:
            if self._conn.execute(
                "UPDATE actions SET status = ?, error = ? WHERE id = ? AND status = ?",
                (
                    UNKNOWN,
                    "Interrupted while running. It may or may not have happened; "
                    "check before trying again.",
                    row["id"],
                    EXECUTING,
                ),
            ).rowcount:
                self._audit(row["id"], UNKNOWN, "system", {"reason": "interrupted"})

    def _audit(self, action_id: str, event: str, actor: str, details: Dict) -> None:
        audit.record(action_id, event, actor, details, path=self.audit_file)

    def close(self) -> None:
        self._conn.close()


def _new_id() -> str:
    return "A" + secrets.token_hex(3).upper()


def _normalize_id(action_id: str) -> str:
    return str(action_id or "").strip().upper()


def _refusal(action: Optional[Action], payload_hash: str) -> str:
    if action is None:
        return "No such action."
    if action.payload_hash != payload_hash:
        return "This approval doesn't match the action's current content."
    if action.status == PENDING:
        return "This action has expired."
    if action.status in (DONE, EXECUTING, UNKNOWN):
        return f"This action is already {action.status}; it will not run again."
    return f"This action is {action.status}."


_store: Optional[ActionStore] = None
_store_lock = threading.Lock()


def get_store() -> ActionStore:
    """The process-wide store under ~/.shield (or SHIELD_HOME)."""
    global _store
    with _store_lock:
        path = get_config_dir() / "actions.db"
        if _store is None or _store.db_path != path:
            hours = 24.0
            try:
                from shield.core.config import load_config

                hours = float(load_config().actions.expire_hours or 24)
            except Exception:  # noqa: BLE001
                pass
            _store = ActionStore(path, expire_hours=hours)
        return _store
