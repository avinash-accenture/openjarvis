# ruff: noqa: E501
"""Dated facts: the Chief of Staff's temporal knowledge graph (after Graphiti).

Beside the passages (keyword + vector search) in memory.db, the Chief of
Staff keeps **facts**: subject, predicate, object, plus

- a **validity window** (``valid_from`` to ``valid_to``): when the fact is
  true in the world, e.g. the EB-2 India cutoff for January 2027;
- a **record time** (``recorded_at``), and ``invalidated_at`` when a later
  reading of the source says otherwise. Facts are never deleted: a changed
  value invalidates the old one (``superseded_by``) and keeps its history;
- an **episode**: the official page (URL, time, hash) it was read from;
- a **topic**: the graph node it hangs off (visa bulletin, a rule's topic),
  so the question's topics find their facts.

Extraction is deterministic (parsers for the USCIS charts, rule checks):
no model, no cloud, nothing personal. Your own dates stay in records.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Iterable, List, Optional

from shield.chief import vocab
from shield.chief.kb import now

SCHEMA = """
CREATE TABLE IF NOT EXISTS episodes (
  id INTEGER PRIMARY KEY, source TEXT NOT NULL, url TEXT NOT NULL, observed_at TEXT NOT NULL, sha256 TEXT NOT NULL,
  UNIQUE(url, sha256));
CREATE TABLE IF NOT EXISTS facts (
  id INTEGER PRIMARY KEY, subject TEXT NOT NULL, predicate TEXT NOT NULL, object TEXT NOT NULL,
  valid_from TEXT NOT NULL DEFAULT '', valid_to TEXT NOT NULL DEFAULT '',
  recorded_at TEXT NOT NULL, invalidated_at TEXT NOT NULL DEFAULT '', superseded_by INTEGER,
  episode_id INTEGER REFERENCES episodes(id), topic_id INTEGER);
CREATE INDEX IF NOT EXISTS facts_key ON facts(subject, predicate, valid_from);
CREATE INDEX IF NOT EXISTS facts_topic ON facts(topic_id);
"""


@dataclass
class Fact:
    id: int
    subject: str
    predicate: str
    object: str
    valid_from: str
    valid_to: str
    recorded_at: str
    invalidated_at: str
    url: str

    @property
    def current(self) -> bool:
        return not self.invalidated_at


def _fact(row: Any) -> Fact:
    return Fact(row["id"], row["subject"], row["predicate"], row["object"], row["valid_from"], row["valid_to"],
                row["recorded_at"], row["invalidated_at"], row["url"] or "")


_SELECT = "SELECT f.*, e.url FROM facts f LEFT JOIN episodes e ON e.id = f.episode_id"


class Facts:
    """The facts layer of a Memory (same SQLite file and lock)."""

    def __init__(self, memory: Any) -> None:
        self.m = memory
        self._conn, self._lock = memory._conn, memory._lock
        self._conn.executescript(SCHEMA)

    def episode(self, source: str, url: str, text: str) -> int:
        """Record that *url* was read (one episode per distinct content)."""
        sha = hashlib.sha256((text or "").encode()).hexdigest()
        with self._lock, self._conn:
            self._conn.execute("INSERT OR IGNORE INTO episodes (source, url, observed_at, sha256) VALUES (?, ?, ?, ?)",
                               (source, url, now(), sha))
            return self._conn.execute("SELECT id FROM episodes WHERE url = ? AND sha256 = ?", (url, sha)).fetchone()["id"]

    def _topic(self, topic: Optional[vocab.Topic]) -> Optional[int]:
        if topic is None:
            return None
        with self._lock, self._conn:
            return self.m._topic_id(topic)

    def assert_fact(self, subject: str, predicate: str, obj: str, *, valid_from: str = "", valid_to: str = "",
                    episode: Optional[int] = None, topic: Optional[vocab.Topic] = None) -> tuple:
        """Record a fact. Returns (id, change): change is 'new', 'same' or 'changed'
        (the earlier value for the same subject, predicate and window is
        invalidated, not deleted)."""
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT id, object FROM facts WHERE subject = ? AND predicate = ? AND valid_from = ? AND invalidated_at = ''",
                (subject, predicate, valid_from)).fetchone()
            if row is not None and row["object"] == obj:
                return row["id"], "same"
        topic_id = self._topic(topic)
        with self._lock, self._conn:
            stamp = now()
            cur = self._conn.execute(
                "INSERT INTO facts (subject, predicate, object, valid_from, valid_to, recorded_at, episode_id, topic_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (subject, predicate, obj, valid_from, valid_to, stamp, episode, topic_id))
            if row is not None:
                self._conn.execute("UPDATE facts SET invalidated_at = ?, superseded_by = ? WHERE id = ?", (stamp, cur.lastrowid, row["id"]))
            return cur.lastrowid, "changed" if row is not None else "new"

    def history(self, subject: str, predicate: str = "", include_invalid: bool = False) -> List[Fact]:
        """Facts about *subject*, oldest validity first."""
        sql = _SELECT + " WHERE f.subject = ?" + (" AND f.predicate = ?" if predicate else "") + \
            ("" if include_invalid else " AND f.invalidated_at = ''") + " ORDER BY f.valid_from, f.recorded_at"
        return [_fact(r) for r in self._conn.execute(sql, (subject, predicate) if predicate else (subject,))]

    def at(self, subject: str, predicate: str, day: str) -> Optional[Fact]:
        """The fact in force on *day* (YYYY-MM-DD)."""
        row = self._conn.execute(_SELECT + " WHERE f.subject = ? AND f.predicate = ? AND f.invalidated_at = '' "
                                 "AND (f.valid_from = '' OR f.valid_from <= ?) AND (f.valid_to = '' OR f.valid_to >= ?) "
                                 "ORDER BY f.valid_from DESC LIMIT 1", (subject, predicate, day, day)).fetchone()
        return _fact(row) if row else None

    def about(self, topics: Iterable[vocab.Topic], day: str, limit: int = 12) -> List[Fact]:
        """Current facts hanging off these topics (graph lookup), in force on *day* or latest."""
        ids = [r["id"] for t in topics for r in self._conn.execute("SELECT id FROM topics WHERE kind = ? AND name = ?", (t.kind, t.name))]
        if not ids:
            return []
        marks = ",".join("?" * len(ids))
        rows = self._conn.execute(_SELECT + f" WHERE f.topic_id IN ({marks}) AND f.invalidated_at = '' "
                                  "AND (f.valid_from = '' OR f.valid_from <= ?) ORDER BY f.valid_from DESC, f.id DESC",
                                  (*ids, day)).fetchall()
        seen, out = set(), []
        for r in rows:  # the latest per subject and predicate
            key = (r["subject"], r["predicate"])
            if key not in seen:
                seen.add(key)
                out.append(_fact(r))
        return out[:limit]

    def changes(self, limit: int = 20) -> List[tuple]:
        """Recent corrections: (old, new) where a source changed a fact."""
        rows = self._conn.execute(_SELECT + " WHERE f.invalidated_at != '' ORDER BY f.invalidated_at DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            new = self._conn.execute(_SELECT + " WHERE f.id = ?", (r["superseded_by"],)).fetchone()
            out.append((_fact(r), _fact(new) if new else None))
        return out

    def stats(self) -> dict:
        q = lambda sql: self._conn.execute(sql).fetchone()[0]  # noqa: E731
        return {"facts": q("SELECT COUNT(*) FROM facts WHERE invalidated_at = ''"),
                "superseded": q("SELECT COUNT(*) FROM facts WHERE invalidated_at != ''"),
                "episodes": q("SELECT COUNT(*) FROM episodes")}


def of(memory: Any) -> Facts:
    """The facts layer for *memory* (created once per Memory)."""
    layer = getattr(memory, "_facts", None)
    if layer is None:
        layer = Facts(memory)
        memory._facts = layer
    return layer
