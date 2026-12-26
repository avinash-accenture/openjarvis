# ruff: noqa: E501
"""The Chief of Staff's local database: $SHIELD_HOME/chief/chief.db (folder 700, file 600).

Tables: ``snapshots`` (the text of each official page when it was read),
``checks`` (each rule against its sources), ``news`` (official updates).
Everything in it is public text except which news matched your documents.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

_SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
  id INTEGER PRIMARY KEY, source TEXT NOT NULL, fetched_at TEXT NOT NULL, ok INTEGER NOT NULL,
  status INTEGER, sha256 TEXT, text TEXT, error TEXT);
CREATE INDEX IF NOT EXISTS snapshots_source ON snapshots(source, id);
CREATE TABLE IF NOT EXISTS checks (
  id INTEGER PRIMARY KEY, rule TEXT NOT NULL, checked_at TEXT NOT NULL, status TEXT NOT NULL,
  missing TEXT, sources TEXT);
CREATE INDEX IF NOT EXISTS checks_rule ON checks(rule, id);
CREATE TABLE IF NOT EXISTS news (
  uid TEXT PRIMARY KEY, source TEXT NOT NULL, title TEXT NOT NULL, url TEXT, published TEXT,
  first_seen TEXT NOT NULL, matched TEXT, notified INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS sitemap (url TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS outbound (
  id INTEGER PRIMARY KEY, at TEXT NOT NULL, destination TEXT NOT NULL, sent TEXT NOT NULL);
"""
KEEP_SNAPSHOTS = 5


def folder() -> Path:
    from shield.core.paths import get_config_dir

    return Path(os.environ.get("SHIELD_CHIEF_DIR") or get_config_dir() / "chief")


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


class KB:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.dir = Path(path).parent if path else folder()
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        self.path = Path(path) if path else self.dir / "chief.db"
        if not self.path.exists():
            os.close(os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600))
        os.chmod(self.path, 0o600)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)

    def close(self) -> None:
        self._conn.close()

    # -- snapshots ---------------------------------------------------------------------

    def save_snapshot(self, source: str, *, ok: bool, status: int = 0, sha256: str = "", text: str = "", error: str = "") -> None:
        with self._lock, self._conn:
            self._conn.execute("INSERT INTO snapshots (source, fetched_at, ok, status, sha256, text, error) VALUES (?,?,?,?,?,?,?)",
                               (source, now(), int(ok), status, sha256, text, error))
            self._conn.execute("DELETE FROM snapshots WHERE source = ? AND id NOT IN (SELECT id FROM snapshots WHERE source = ? ORDER BY id DESC LIMIT ?)",
                               (source, source, KEEP_SNAPSHOTS))

    def latest(self, source: str, ok_only: bool = True) -> Optional[sqlite3.Row]:
        q = "SELECT * FROM snapshots WHERE source = ?" + (" AND ok = 1" if ok_only else "") + " ORDER BY id DESC LIMIT 1"
        return self._conn.execute(q, (source,)).fetchone()

    def previous_ok(self, source: str) -> Optional[sqlite3.Row]:
        rows = self._conn.execute("SELECT * FROM snapshots WHERE source = ? AND ok = 1 ORDER BY id DESC LIMIT 2", (source,)).fetchall()
        return rows[1] if len(rows) > 1 else None

    # -- rule checks -------------------------------------------------------------------

    def save_check(self, rule: str, status: str, missing: List[str], sources: Dict[str, Any]) -> None:
        with self._lock, self._conn:
            self._conn.execute("INSERT INTO checks (rule, checked_at, status, missing, sources) VALUES (?,?,?,?,?)",
                               (rule, now(), status, json.dumps(missing), json.dumps(sources)))

    def last_check(self, rule: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute("SELECT * FROM checks WHERE rule = ? ORDER BY id DESC LIMIT 1", (rule,)).fetchone()
        if row is None:
            return None
        return {"rule": row["rule"], "checked_at": row["checked_at"], "status": row["status"],
                "missing": json.loads(row["missing"] or "[]"), "sources": json.loads(row["sources"] or "{}")}

    # -- news ------------------------------------------------------------------------------

    def add_news(self, uid: str, source: str, title: str, url: str, published: str, matched: List[str]) -> bool:
        """True if it's new."""
        with self._lock, self._conn:
            cur = self._conn.execute("INSERT OR IGNORE INTO news (uid, source, title, url, published, first_seen, matched) VALUES (?,?,?,?,?,?,?)",
                                     (uid, source, title, url, published, now(), json.dumps(matched)))
            return cur.rowcount > 0

    def news(self, limit: int = 20, matched_only: bool = True, unnotified: bool = False) -> List[Dict[str, Any]]:
        q = "SELECT * FROM news WHERE 1=1" + (" AND matched != '[]'" if matched_only else "") + (" AND notified = 0" if unnotified else "")
        rows = self._conn.execute(q + " ORDER BY published DESC, first_seen DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r, matched=json.loads(r["matched"] or "[]")) for r in rows]

    def mark_notified(self, uids: List[str]) -> None:
        with self._lock, self._conn:
            self._conn.executemany("UPDATE news SET notified = 1 WHERE uid = ?", [(u,) for u in uids])


    # -- settings and the USCIS site map -------------------------------------------------

    def meta(self, key: str) -> str:
        row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else ""

    def set_meta(self, key: str, value: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))

    def set_sitemap(self, urls: List[str]) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM sitemap")
            self._conn.executemany("INSERT OR IGNORE INTO sitemap (url) VALUES (?)", [(u,) for u in urls])

    def sitemap(self) -> List[str]:
        return [r["url"] for r in self._conn.execute("SELECT url FROM sitemap")]

    # -- what left the Mac ---------------------------------------------------------------

    def log_outbound(self, destination: str, sent: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("INSERT INTO outbound (at, destination, sent) VALUES (?,?,?)", (now(), destination, sent[:500]))
            self._conn.execute("DELETE FROM outbound WHERE id NOT IN (SELECT id FROM outbound ORDER BY id DESC LIMIT 2000)")

    def outbound(self, limit: int = 30) -> List[Dict[str, Any]]:
        return [dict(r) for r in self._conn.execute("SELECT at, destination, sent FROM outbound ORDER BY id DESC LIMIT ?", (limit,))]


_kb: Optional[KB] = None


def get_kb() -> KB:
    global _kb
    path = folder() / "chief.db"
    if _kb is None or _kb.path != path:
        _kb = KB(path)
    return _kb


def exists() -> bool:
    return (folder() / "chief.db").exists()
