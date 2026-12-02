# ruff: noqa: E501
"""Notes store: ~/.shield/notes.db (SQLite + FTS5 full-text search).

Notes are your own words ("Note: call the plumber about the leak"). Unlike
memories they are not added to conversations automatically; SHIELD reads
them only when you ask ("what did I note about the plumber?"). Secrets are
refused here too: keep passwords in the Passwords app.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from shield.actions import audit
from shield.core.paths import get_config_dir
from shield.personal_memory import policy
from shield.personal_memory.store import _expand, _parse_id, _terms

MAX_NOTE = 4000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    source TEXT NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    provenance TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class NoteRefused(ValueError):
    """A note that may not be stored (message says why)."""


@dataclass
class Note:
    id: int
    text: str
    source: str
    pinned: bool
    created_at: str
    updated_at: str
    provenance: Dict[str, Any]

    @property
    def ref(self) -> str:
        return f"n{self.id}"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "ref": self.ref,
            "text": self.text,
            "source": self.source,
            "pinned": self.pinned,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "provenance": self.provenance,
        }


def _row(row: sqlite3.Row) -> Note:
    return Note(
        id=int(row["id"]),
        text=row["text"],
        source=row["source"],
        pinned=bool(row["pinned"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        provenance=json.loads(row["provenance"] or "{}"),
    )


def _check(text: str) -> str:
    text = str(text or "").strip()
    if not text:
        raise NoteRefused("The note is empty.")
    if len(text) > MAX_NOTE:
        raise NoteRefused(f"Notes are limited to {MAX_NOTE} characters.")
    reason = policy.refusal(text[: policy.MAX_TEXT]) if len(text) <= policy.MAX_TEXT else None
    if reason is None:
        # Long notes: still look for secrets, ignoring the memory length limit.
        for chunk in (text[i : i + policy.MAX_TEXT] for i in range(0, len(text), policy.MAX_TEXT)):
            reason = policy.refusal(chunk)
            if reason:
                break
    if reason:
        raise NoteRefused(reason.replace("SHIELD never stores", "SHIELD doesn't keep"))
    return text


class NotesStore:
    def __init__(self, db_path: Optional[Path] = None, audit_file: Optional[Path] = None):
        self.db_path = Path(db_path or get_config_dir() / "notes.db")
        self.audit_file = audit_file or (get_config_dir() / "logs" / "notes.jsonl")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        new_file = not self.db_path.exists()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(_SCHEMA)
            try:
                self._conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING "
                    "fts5(text, content='notes', content_rowid='id')"
                )
                self.fts = True
            except sqlite3.OperationalError:
                self.fts = False
        if new_file:
            os.chmod(self.db_path, 0o600)

    def add(self, text: str, *, source: str = "you", provenance: Optional[Dict] = None) -> Note:
        text = _check(text)
        now = _now()
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO notes (text, source, provenance, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (text, source, json.dumps(provenance or {}, ensure_ascii=False), now, now),
            )
            note_id = int(cursor.lastrowid)
            if self.fts:
                self._conn.execute("INSERT INTO notes_fts (rowid, text) VALUES (?, ?)", (note_id, text))
        audit.record(f"n{note_id}", "created", source, {}, path=self.audit_file)
        return self.get(note_id)  # type: ignore[return-value]

    def update(self, note_id: Any, text: str) -> Note:
        current = self.get(note_id)
        if current is None:
            raise NoteRefused("No such note.")
        text = _check(text)
        with self._lock:
            if self.fts:
                self._conn.execute(
                    "INSERT INTO notes_fts (notes_fts, rowid, text) VALUES ('delete', ?, ?)",
                    (current.id, current.text),
                )
                self._conn.execute("INSERT INTO notes_fts (rowid, text) VALUES (?, ?)", (current.id, text))
            self._conn.execute(
                "UPDATE notes SET text = ?, updated_at = ? WHERE id = ?", (text, _now(), current.id)
            )
        audit.record(current.ref, "updated", "you", {}, path=self.audit_file)
        return self.get(current.id)  # type: ignore[return-value]

    def set_pinned(self, note_id: Any, pinned: bool) -> Note:
        current = self.get(note_id)
        if current is None:
            raise NoteRefused("No such note.")
        with self._lock:
            self._conn.execute("UPDATE notes SET pinned = ? WHERE id = ?", (int(pinned), current.id))
        return self.get(current.id)  # type: ignore[return-value]

    def delete(self, note_id: Any) -> Note:
        current = self.get(note_id)
        if current is None:
            raise NoteRefused("No such note.")
        with self._lock:
            if self.fts:
                self._conn.execute(
                    "INSERT INTO notes_fts (notes_fts, rowid, text) VALUES ('delete', ?, ?)",
                    (current.id, current.text),
                )
            self._conn.execute("DELETE FROM notes WHERE id = ?", (current.id,))
        audit.record(current.ref, "deleted", "you", {}, path=self.audit_file)
        return current

    def get(self, note_id: Any) -> Optional[Note]:
        parsed = _parse_id(str(note_id).lower().replace("n", "k", 1)) if str(note_id).lower().startswith("n") else _parse_id(note_id)
        if parsed is None:
            return None
        with self._lock:
            row = self._conn.execute("SELECT * FROM notes WHERE id = ?", (parsed,)).fetchone()
        return _row(row) if row else None

    def list(self, limit: int = 200) -> List[Note]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM notes ORDER BY pinned DESC, created_at DESC, id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [_row(r) for r in rows]

    def search(self, query: str, limit: int = 10) -> List[Note]:
        terms = _expand(_terms(query))
        if not terms:
            return []
        with self._lock:
            if self.fts:
                match = " OR ".join(f'"{t}"*' for t in terms)
                rows = self._conn.execute(
                    "SELECT n.* FROM notes_fts f JOIN notes n ON n.id = f.rowid "
                    "WHERE notes_fts MATCH ? ORDER BY bm25(notes_fts) LIMIT ?",
                    (match, limit),
                ).fetchall()
            else:
                clause = " OR ".join("lower(text) LIKE ?" for _ in terms)
                rows = self._conn.execute(
                    f"SELECT * FROM notes WHERE {clause} ORDER BY created_at DESC LIMIT ?",
                    (*[f"%{t}%" for t in terms], limit),
                ).fetchall()
        return [_row(r) for r in rows]

    def close(self) -> None:
        self._conn.close()


_store: Optional[NotesStore] = None
_store_lock = threading.Lock()


def get_store() -> NotesStore:
    global _store
    with _store_lock:
        path = get_config_dir() / "notes.db"
        if _store is None or _store.db_path != path:
            _store = NotesStore(path)
        return _store
