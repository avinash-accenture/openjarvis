# ruff: noqa: E501
"""Local memory database: ~/.shield/personal_memory.db (SQLite + FTS5).

Each memory keeps when and how it was learned (source, the question that
led to it, timestamps) and every earlier wording (versions), so SHIELD can
say "on Nov 30 you told me..." and you can see what changed. Deleting is
real deletion: the row, its versions and its search entry are removed. The
audit log records that something was deleted, not what it said.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from shield.actions import audit
from shield.core.paths import get_config_dir
from shield.personal_memory import policy

ACTIVE = "active"
SUGGESTED = "suggested"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    norm TEXT NOT NULL,
    category TEXT NOT NULL,
    status TEXT NOT NULL,
    source TEXT NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    sensitive INTEGER NOT NULL DEFAULT 0,
    provenance TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_used_at TEXT NOT NULL DEFAULT '',
    use_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS memory_versions (
    memory_id INTEGER NOT NULL,
    text TEXT NOT NULL,
    source TEXT NOT NULL,
    replaced_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS memories_status ON memories(status);
"""

_STOPWORDS = set(
    """a an the and or but if of to in on at for with about from by is are was
    were be been it its this that these those i me my mine you your we our us
    what when where who whom which why how do does did can could would should
    will shall tell know remember any some there their they them he she his
    her please much many more most very just also than then so not no yes""".split()
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Memory:
    id: int
    text: str
    category: str
    status: str
    source: str
    pinned: bool
    sensitive: bool
    created_at: str
    updated_at: str
    provenance: Dict[str, Any] = field(default_factory=dict)
    last_used_at: str = ""
    use_count: int = 0
    versions: List[Dict[str, str]] = field(default_factory=list)

    @property
    def ref(self) -> str:
        return f"k{self.id}"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "ref": self.ref,
            "text": self.text,
            "category": self.category,
            "status": self.status,
            "source": self.source,
            "pinned": self.pinned,
            "sensitive": self.sensitive,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "provenance": self.provenance,
            "last_used_at": self.last_used_at,
            "use_count": self.use_count,
            "versions": self.versions,
        }


class MemoryRefused(ValueError):
    """A memory that may not be stored or changed (message says why)."""


class MemoryStore:
    def __init__(
        self, db_path: Optional[Path] = None, audit_file: Optional[Path] = None
    ):
        self.db_path = Path(db_path or get_config_dir() / "personal_memory.db")
        self.audit_file = audit_file or (get_config_dir() / "logs" / "memory.jsonl")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        new_file = not self.db_path.exists()
        self._conn = sqlite3.connect(
            str(self.db_path), check_same_thread=False, isolation_level=None
        )
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(_SCHEMA)
            try:
                self._conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING "
                    "fts5(text, category, content='memories', content_rowid='id')"
                )
                self.fts = True
            except sqlite3.OperationalError:  # SQLite built without FTS5
                self.fts = False
        if new_file:
            os.chmod(self.db_path, 0o600)

    # -- writing ----------------------------------------------------------

    def add(
        self,
        text: str,
        *,
        source: str,
        trusted: bool,
        category: str = "",
        pinned: Optional[bool] = None,
        provenance: Optional[Dict[str, Any]] = None,
    ) -> Memory:
        """Store a memory (or return the identical one already stored)."""
        text = " ".join(str(text).split())
        reason = policy.refusal(text)
        if reason:
            raise MemoryRefused(reason)
        category = (
            category if category in policy.CATEGORIES else policy.guess_category(text)
        )
        norm = policy.normalize(text)
        sensitive = policy.is_sensitive(text)
        if pinned is None:
            # Only your own standing instructions are pinned automatically;
            # a suggestion never is, even after you keep it.
            pinned = trusted and bool(policy.STANDING.search(text)) and not sensitive
        status = ACTIVE if trusted else SUGGESTED
        with self._lock:
            existing = self._conn.execute(
                "SELECT id, status FROM memories WHERE norm = ?", (norm,)
            ).fetchone()
            if existing:
                if trusted and existing["status"] != ACTIVE:
                    self._conn.execute(
                        "UPDATE memories SET status = ?, source = ?, updated_at = ? "
                        "WHERE id = ?",
                        (ACTIVE, source, _now(), existing["id"]),
                    )
                    self._audit(existing["id"], "accepted", source)
                return self.get(existing["id"])  # type: ignore[return-value]
            now = _now()
            cursor = self._conn.execute(
                "INSERT INTO memories (text, norm, category, status, source, pinned, "
                "sensitive, provenance, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    text,
                    norm,
                    category,
                    status,
                    source,
                    int(pinned),
                    int(sensitive),
                    json.dumps(provenance or {}, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            memory_id = int(cursor.lastrowid)
            self._index(memory_id, text, category)
        self._audit(
            memory_id, "created", source, {"status": status, "category": category}
        )
        return self.get(memory_id)  # type: ignore[return-value]

    def update(
        self,
        memory_id: int,
        text: str,
        *,
        source: str,
        category: str = "",
    ) -> Memory:
        """Change the wording; the old wording is kept as a version."""
        current = self.get(memory_id)
        if current is None:
            raise MemoryRefused("No such memory.")
        text = " ".join(str(text).split())
        reason = policy.refusal(text)
        if reason:
            raise MemoryRefused(reason)
        category = category if category in policy.CATEGORIES else current.category
        with self._lock:
            self._conn.execute(
                "INSERT INTO memory_versions (memory_id, text, source, replaced_at) "
                "VALUES (?, ?, ?, ?)",
                (memory_id, current.text, current.source, _now()),
            )
            self._unindex(memory_id, current.text, current.category)
            self._conn.execute(
                "UPDATE memories SET text = ?, norm = ?, category = ?, source = ?, "
                "sensitive = ?, updated_at = ? WHERE id = ?",
                (
                    text,
                    policy.normalize(text),
                    category,
                    source,
                    int(policy.is_sensitive(text)),
                    _now(),
                    memory_id,
                ),
            )
            self._index(memory_id, text, category)
        self._audit(memory_id, "updated", source)
        return self.get(memory_id)  # type: ignore[return-value]

    def accept(self, memory_id: int, source: str = "you") -> Memory:
        with self._lock:
            changed = self._conn.execute(
                "UPDATE memories SET status = ?, updated_at = ? WHERE id = ? AND status = ?",
                (ACTIVE, _now(), memory_id, SUGGESTED),
            ).rowcount
        if not changed:
            raise MemoryRefused("No suggested memory with that id.")
        self._audit(memory_id, "accepted", source)
        return self.get(memory_id)  # type: ignore[return-value]

    def set_pinned(self, memory_id: int, pinned: bool) -> Memory:
        with self._lock:
            self._conn.execute(
                "UPDATE memories SET pinned = ?, updated_at = ? WHERE id = ?",
                (int(pinned), _now(), memory_id),
            )
        self._audit(memory_id, "pinned" if pinned else "unpinned", "you")
        memory = self.get(memory_id)
        if memory is None:
            raise MemoryRefused("No such memory.")
        return memory

    def delete(self, memory_id: int, source: str = "you") -> None:
        current = self.get(memory_id)
        if current is None:
            raise MemoryRefused("No such memory.")
        with self._lock:
            self._unindex(memory_id, current.text, current.category)
            self._conn.execute(
                "DELETE FROM memory_versions WHERE memory_id = ?", (memory_id,)
            )
            self._conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
        self._audit(memory_id, "deleted", source)

    def clear(self) -> int:
        with self._lock:
            ids = [r["id"] for r in self._conn.execute("SELECT id FROM memories")]
        for memory_id in ids:
            self.delete(memory_id)
        return len(ids)

    # -- reading ----------------------------------------------------------

    def get(self, memory_id: Any) -> Optional[Memory]:
        memory_id = _parse_id(memory_id)
        if memory_id is None:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM memories WHERE id = ?", (memory_id,)
            ).fetchone()
            if row is None:
                return None
            versions = self._conn.execute(
                "SELECT text, source, replaced_at FROM memory_versions "
                "WHERE memory_id = ? ORDER BY replaced_at",
                (memory_id,),
            ).fetchall()
        memory = _row(row)
        memory.versions = [dict(v) for v in versions]
        return memory

    def list(self, status: Optional[str] = None, limit: int = 500) -> List[Memory]:
        with self._lock:
            if status:
                rows = self._conn.execute(
                    "SELECT * FROM memories WHERE status = ? ORDER BY updated_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM memories ORDER BY updated_at DESC LIMIT ?", (limit,)
                ).fetchall()
        return [_row(r) for r in rows]

    def search(
        self,
        query: str,
        *,
        limit: int = 5,
        include_suggested: bool = False,
        include_sensitive: bool = True,
    ) -> List[Memory]:
        """Most relevant memories for *query* (best first)."""
        terms = _expand(_terms(query))
        if not terms:
            return []
        statuses = (ACTIVE, SUGGESTED) if include_suggested else (ACTIVE,)
        marks = ",".join("?" * len(statuses))
        sensitive_clause = "" if include_sensitive else " AND m.sensitive = 0"
        with self._lock:
            if self.fts:
                match = " OR ".join(f'"{t}"*' for t in terms)
                rows = self._conn.execute(
                    "SELECT m.* FROM memories_fts f JOIN memories m ON m.id = f.rowid "
                    f"WHERE memories_fts MATCH ? AND m.status IN ({marks}){sensitive_clause} "
                    "ORDER BY bm25(memories_fts) LIMIT ?",
                    (match, *statuses, limit * 3),
                ).fetchall()
            else:
                clause = " OR ".join("m.norm LIKE ?" for _ in terms)
                rows = self._conn.execute(
                    f"SELECT m.* FROM memories m WHERE ({clause}) "
                    f"AND m.status IN ({marks}){sensitive_clause} LIMIT ?",
                    (*[f"%{t}%" for t in terms], *statuses, limit * 3),
                ).fetchall()
        memories = [_row(r) for r in rows]

        # Prefer memories matching more of the question's words.
        def overlap(memory: Memory) -> int:
            words = set(_terms(memory.text + " " + memory.category))
            return sum(1 for t in terms if any(w.startswith(t) for w in words))

        memories.sort(key=overlap, reverse=True)
        return [m for m in memories if overlap(m) > 0][:limit]

    def pinned(self, limit: int = 6) -> List[Memory]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM memories WHERE pinned = 1 AND status = ? AND sensitive = 0 "
                "ORDER BY updated_at DESC LIMIT ?",
                (ACTIVE, limit),
            ).fetchall()
        return [_row(r) for r in rows]

    def mark_used(self, memories: List[Memory]) -> None:
        if not memories:
            return
        with self._lock:
            self._conn.executemany(
                "UPDATE memories SET use_count = use_count + 1, last_used_at = ? WHERE id = ?",
                [(_now(), m.id) for m in memories],
            )

    # -- internals --------------------------------------------------------

    def _index(self, memory_id: int, text: str, category: str) -> None:
        if self.fts:
            self._conn.execute(
                "INSERT INTO memories_fts (rowid, text, category) VALUES (?, ?, ?)",
                (memory_id, text, category),
            )

    def _unindex(self, memory_id: int, text: str, category: str) -> None:
        if self.fts:
            self._conn.execute(
                "INSERT INTO memories_fts (memories_fts, rowid, text, category) "
                "VALUES ('delete', ?, ?, ?)",
                (memory_id, text, category),
            )

    def _audit(
        self, memory_id: int, event: str, actor: str, details: Optional[Dict] = None
    ) -> None:
        audit.record(f"k{memory_id}", event, actor, details or {}, path=self.audit_file)

    def close(self) -> None:
        self._conn.close()


def _row(row: sqlite3.Row) -> Memory:
    return Memory(
        id=int(row["id"]),
        text=row["text"],
        category=row["category"],
        status=row["status"],
        source=row["source"],
        pinned=bool(row["pinned"]),
        sensitive=bool(row["sensitive"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        provenance=json.loads(row["provenance"] or "{}"),
        last_used_at=row["last_used_at"],
        use_count=int(row["use_count"]),
    )


def _parse_id(value: Any) -> Optional[int]:
    match = re.fullmatch(r"\s*\[?k?(\d+)\]?\s*", str(value), re.IGNORECASE)
    return int(match.group(1)) if match else None


def _terms(text: str) -> List[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    seen: List[str] = []
    for word in words:
        if len(word) < 3 and not word.isdigit():
            continue
        if word in _STOPWORDS or word in seen:
            continue
        # A light plural/possessive trim so "sister's" finds "sister".
        stem = re.sub(r"(?<=[a-z]{3})(?:'s|s)$", "", word)
        seen.append(stem)
    return seen[:12]


#: Everyday topics whose memories rarely share a word with the question
#: ("any food restrictions?" -> "I'm vegetarian"). Used only for searching.
_RELATED = {
    "food": "vegetarian vegan allergic allergy gluten halal kosher diet eat",
    "eat": "vegetarian vegan allergic allergy gluten halal kosher diet food",
    "restaurant": "vegetarian vegan allergic allergy gluten halal kosher diet",
    "diet": "vegetarian vegan allergic allergy gluten halal kosher food",
    "dinner": "vegetarian vegan allergic allergy gluten diet",
    "lunch": "vegetarian vegan allergic allergy gluten diet",
    "allerg": "allergic allergy nut peanut gluten shellfish",
    "boss": "manager",
    "manager": "boss",
    "doctor": "dr clinic physician",
    "mom": "mum mother",
    "mum": "mom mother",
    "mother": "mom mum",
    "dad": "father",
    "father": "dad",
    "kid": "son daughter child children",
    "children": "son daughter kid",
    "wife": "partner spouse",
    "husband": "partner spouse",
    "partner": "wife husband spouse",
    "home": "live address flat apartment house",
    "address": "live home flat apartment",
    "job": "work company office employer",
    "work": "job company office employer project",
    "exercise": "gym workout run running swim",
    "workout": "gym exercise",
}


def _expand(terms: List[str]) -> List[str]:
    out = list(terms)
    for term in terms:
        for key, related in _RELATED.items():
            if term.startswith(key):
                out.extend(w for w in related.split() if w not in out)
    return out[:24]


_store: Optional[MemoryStore] = None
_store_lock = threading.Lock()


def get_store() -> MemoryStore:
    global _store
    with _store_lock:
        path = get_config_dir() / "personal_memory.db"
        if _store is None or _store.db_path != path:
            _store = MemoryStore(path)
        return _store
