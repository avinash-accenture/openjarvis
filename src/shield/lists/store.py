# ruff: noqa: E501
"""Lists store: ~/.shield/lists.db (SQLite, WAL).

Items belong to a list (a shop such as "Costco", or any name such as
"Groceries"). Every change is written to a numbered change log together with
the item as it now is, so a client that knows the last number it saw can
catch up with ``changes_since`` and then follow new changes live. Ticking an
item off keeps it (done) until the list is cleared, so a mistaken tick can be
undone by anyone.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from shield.core.paths import get_config_dir

MAX_ITEM = 200
MAX_ITEMS_PER_LIST = 500
KEEP_CHANGES = 2000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS lists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    is_store INTEGER NOT NULL DEFAULT 0,
    position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    list_id INTEGER NOT NULL REFERENCES lists(id),
    text TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    added_by TEXT NOT NULL DEFAULT '',
    done_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS items_list ON items(list_id, deleted, done);
CREATE TABLE IF NOT EXISTS changes (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    data TEXT NOT NULL,
    at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ListRefused(ValueError):
    """A change that can't be made (message says why)."""


class Conflict(ListRefused):
    """Someone else changed the item first."""


@dataclass
class ListItem:
    id: int
    list: str
    text: str
    done: bool
    added_by: str
    done_by: str
    created_at: str
    updated_at: str
    deleted: bool
    version: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "list": self.list,
            "text": self.text,
            "done": self.done,
            "added_by": self.added_by,
            "done_by": self.done_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "deleted": self.deleted,
            "version": self.version,
        }


_ARTICLES = re.compile(r"^(?:some|a|an|the|more|extra|another)\s+", re.I)


def clean_text(text: str) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip().strip(".,;!")
    text = _ARTICLES.sub("", text).strip()
    if not text:
        raise ListRefused("The item is empty.")
    if len(text) > MAX_ITEM:
        raise ListRefused(f"Items are limited to {MAX_ITEM} characters.")
    return text


def _stem(word: str) -> str:
    word = word.lower().strip("'’")
    for suffix in ("ies", "es", "s"):
        if len(word) > 3 and word.endswith(suffix):
            return word[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return word


def item_key(text: str) -> Tuple[str, ...]:
    """Words of an item, singular and lower case: 'Eggs' == 'egg'."""
    words = re.findall(r"[\w'’]+", _ARTICLES.sub("", text.lower()))
    return tuple(_stem(w) for w in words)


def matches(item_text: str, wanted: str) -> bool:
    item, want = item_key(item_text), item_key(wanted)
    if not want:
        return False
    if item == want:
        return True
    n = len(want)
    return any(item[i : i + n] == want for i in range(len(item) - n + 1))


class ListsStore:
    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = Path(db_path or get_config_dir() / "lists.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        new_file = not self.db_path.exists()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False, isolation_level=None, timeout=10)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(_SCHEMA)
        if new_file:
            os.chmod(self.db_path, 0o600)

    # -- lists ---------------------------------------------------------------

    def ensure_lists(self, stores: Iterable[str], default_list: str = "") -> None:
        """Create the shop lists and the default list if they are missing."""
        names = [(s, 1) for s in stores if str(s).strip()]
        if default_list.strip():
            names.append((default_list, 0))
        with self._lock:
            for position, (name, is_store) in enumerate(names):
                if self._list_row(name) is None:
                    self._create_list(name.strip(), is_store, position)

    def _list_row(self, name: str) -> Optional[sqlite3.Row]:
        return self._conn.execute("SELECT * FROM lists WHERE name = ?", (name.strip(),)).fetchone()

    def _create_list(self, name: str, is_store: int, position: Optional[int] = None) -> sqlite3.Row:
        if not name or len(name) > 60:
            raise ListRefused("List names are 1 to 60 characters.")
        if position is None:
            row = self._conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM lists").fetchone()
            position = int(row[0])
        self._conn.execute(
            "INSERT INTO lists (name, is_store, position, created_at) VALUES (?, ?, ?, ?)",
            (name, int(is_store), position, _now()),
        )
        row = self._list_row(name)
        self._log("list", self._list_dict(row))
        return row

    def _list_dict(self, row: sqlite3.Row, deleted: bool = False) -> Dict[str, Any]:
        return {"id": int(row["id"]), "name": row["name"], "is_store": bool(row["is_store"]), "position": int(row["position"]), "deleted": deleted}

    def lists(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT l.*, (SELECT COUNT(*) FROM items i WHERE i.list_id = l.id AND i.deleted = 0 AND i.done = 0) AS open "
                "FROM lists l ORDER BY position, id"
            ).fetchall()
        return [{**self._list_dict(r), "open": int(r["open"])} for r in rows]

    def list_names(self) -> List[str]:
        return [entry["name"] for entry in self.lists()]

    def create_list(self, name: str, *, is_store: bool = False) -> Dict[str, Any]:
        name = re.sub(r"\s+", " ", str(name or "")).strip()
        with self._lock:
            row = self._list_row(name)
            if row is None:
                row = self._create_list(name, int(is_store))
        return self._list_dict(row)

    def delete_list(self, name: str, actor: str = "you") -> None:
        with self._lock:
            row = self._list_row(name)
            if row is None:
                raise ListRefused(f"There is no {name} list.")
            for item in self._items_where("i.list_id = ? AND i.deleted = 0", (row["id"],)):
                self._delete(item, actor)
            self._conn.execute("DELETE FROM lists WHERE id = ?", (row["id"],))
            self._log("list", self._list_dict(row, deleted=True))

    # -- items ---------------------------------------------------------------

    def _items_where(self, where: str, args: tuple) -> List[ListItem]:
        rows = self._conn.execute(
            "SELECT i.*, l.name AS list_name FROM items i JOIN lists l ON l.id = i.list_id "
            f"WHERE {where} ORDER BY i.done, i.created_at, i.id",
            args,
        ).fetchall()
        return [
            ListItem(
                id=int(r["id"]), list=r["list_name"], text=r["text"], done=bool(r["done"]),
                added_by=r["added_by"], done_by=r["done_by"], created_at=r["created_at"],
                updated_at=r["updated_at"], deleted=bool(r["deleted"]), version=int(r["version"]),
            )
            for r in rows
        ]

    def get(self, item_id: int) -> Optional[ListItem]:
        with self._lock:
            found = self._items_where("i.id = ?", (int(item_id),))
        return found[0] if found else None

    def items(self, list_name: Optional[str] = None, *, include_done: bool = True) -> List[ListItem]:
        where, args = ["i.deleted = 0"], []
        if list_name:
            where.append("l.name = ?")
            args.append(list_name.strip())
        if not include_done:
            where.append("i.done = 0")
        with self._lock:
            return self._items_where(" AND ".join(where), tuple(args))

    def add(self, list_name: str, texts: Iterable[str], actor: str = "you") -> Tuple[List[ListItem], List[ListItem]]:
        """Add items. Returns (added, already_there). An item ticked off
        earlier comes back instead of being added twice."""
        cleaned = [clean_text(t) for t in texts]
        if not cleaned:
            raise ListRefused("Nothing to add.")
        added: List[ListItem] = []
        already: List[ListItem] = []
        with self._lock:
            row = self._list_row(list_name) or self._create_list(re.sub(r"\s+", " ", list_name).strip(), 0)
            current = self._items_where("i.list_id = ? AND i.deleted = 0", (row["id"],))
            for text in cleaned:
                same = next((i for i in current if item_key(i.text) == item_key(text)), None)
                if same is not None and not same.done:
                    already.append(same)
                    continue
                if same is not None:  # ticked off before: bring it back
                    added.append(self._update(same, {"done": 0, "done_by": "", "added_by": actor}))
                    continue
                if len(current) + len(added) >= MAX_ITEMS_PER_LIST:
                    raise ListRefused(f"The {row['name']} list is full ({MAX_ITEMS_PER_LIST} items).")
                now = _now()
                cursor = self._conn.execute(
                    "INSERT INTO items (list_id, text, added_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                    (row["id"], text, actor, now, now),
                )
                item = self._items_where("i.id = ?", (int(cursor.lastrowid),))[0]
                self._log("item", item.to_dict())
                added.append(item)
        return added, already

    def _update(self, item: ListItem, fields: Dict[str, Any]) -> ListItem:
        sets = ", ".join(f"{k} = ?" for k in fields)
        self._conn.execute(
            f"UPDATE items SET {sets}, updated_at = ?, version = version + 1 WHERE id = ?",
            (*fields.values(), _now(), item.id),
        )
        fresh = self._items_where("i.id = ?", (item.id,))[0]
        self._log("item", fresh.to_dict())
        return fresh

    def _checked(self, item_id: int, version: Optional[int]) -> ListItem:
        found = self._items_where("i.id = ? AND i.deleted = 0", (int(item_id),))
        if not found:
            raise ListRefused("That item is no longer on the list.")
        if version is not None and int(version) != found[0].version:
            raise Conflict("Someone changed this item a moment ago.")
        return found[0]

    def set_done(self, item_id: int, done: bool, actor: str = "you", version: Optional[int] = None) -> ListItem:
        with self._lock:
            item = self._checked(item_id, None)  # ticking is safe to repeat
            if item.done == bool(done):
                return item
            return self._update(item, {"done": int(bool(done)), "done_by": actor if done else ""})

    def edit(self, item_id: int, text: str, actor: str = "you", version: Optional[int] = None) -> ListItem:
        text = clean_text(text)
        with self._lock:
            item = self._checked(item_id, version)
            return self._update(item, {"text": text})

    def move(self, item_id: int, list_name: str, actor: str = "you") -> ListItem:
        with self._lock:
            item = self._checked(item_id, None)
            row = self._list_row(list_name) or self._create_list(list_name.strip(), 0)
            return self._update(item, {"list_id": int(row["id"])})

    def _delete(self, item: ListItem, actor: str) -> None:
        self._conn.execute(
            "UPDATE items SET deleted = 1, updated_at = ?, version = version + 1 WHERE id = ?", (_now(), item.id)
        )
        self._log("item", {**item.to_dict(), "deleted": True, "version": item.version + 1})

    def delete(self, item_id: int, actor: str = "you") -> ListItem:
        with self._lock:
            item = self._checked(item_id, None)
            self._delete(item, actor)
            return item

    def tick_matching(self, wanted: Iterable[str], list_name: Optional[str] = None, actor: str = "you") -> Tuple[List[ListItem], List[str]]:
        """Tick off open items that match each name. Returns (ticked, not_found)."""
        ticked: List[ListItem] = []
        missing: List[str] = []
        with self._lock:
            open_items = self.items(list_name, include_done=False)
            for name in wanted:
                exact = [i for i in open_items if item_key(i.text) == item_key(name)]
                hits = exact or [i for i in open_items if matches(i.text, name)]
                hits = [h for h in hits if h.id not in {t.id for t in ticked}]
                if not hits:
                    missing.append(name)
                for hit in hits:
                    ticked.append(self._update(hit, {"done": 1, "done_by": actor}))
        return ticked, missing

    def clear(self, list_name: Optional[str], actor: str = "you", *, done_only: bool = True) -> int:
        """Remove ticked items (or everything) from a list, or from all lists."""
        with self._lock:
            targets = [i for i in self.items(list_name) if i.done or not done_only]
            for item in targets:
                self._delete(item, actor)
        return len(targets)

    # -- change log ----------------------------------------------------------

    def _log(self, kind: str, data: Dict[str, Any]) -> None:
        cursor = self._conn.execute(
            "INSERT INTO changes (kind, data, at) VALUES (?, ?, ?)",
            (kind, json.dumps(data, ensure_ascii=False), _now()),
        )
        seq = int(cursor.lastrowid)
        if seq % 100 == 0:
            self._conn.execute("DELETE FROM changes WHERE seq <= ?", (seq - KEEP_CHANGES,))

    def head(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COALESCE(MAX(seq), 0) FROM changes").fetchone()
        return int(row[0])

    def changes_since(self, seq: int, limit: int = 500) -> Dict[str, Any]:
        """Changes after *seq*. ``reset`` means the client must reload: it
        is too far behind (the log is trimmed) or ahead (a new database)."""
        with self._lock:
            first = self._conn.execute("SELECT MIN(seq), MAX(seq) FROM changes").fetchone()
            low, high = int(first[0] or 0), int(first[1] or 0)
            if seq > high or (seq and low and seq < low - 1):
                return {"seq": high, "reset": True, "changes": []}
            rows = self._conn.execute(
                "SELECT * FROM changes WHERE seq > ? ORDER BY seq LIMIT ?", (int(seq), limit)
            ).fetchall()
        changes = [{"seq": int(r["seq"]), "kind": r["kind"], "data": json.loads(r["data"]), "at": r["at"]} for r in rows]
        return {"seq": changes[-1]["seq"] if changes else max(seq, 0), "reset": False, "changes": changes}

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            seq = self.head()
            return {"seq": seq, "lists": self.lists(), "items": [i.to_dict() for i in self.items()]}

    def close(self) -> None:
        self._conn.close()


_store: Optional[ListsStore] = None
_store_lock = threading.Lock()


def get_store() -> ListsStore:
    """The lists store, with your shops' lists created on first use."""
    global _store
    with _store_lock:
        path = get_config_dir() / "lists.db"
        if _store is None or _store.db_path != path:
            _store = ListsStore(path)
            try:
                from shield.lists.names import settings

                cfg = settings()
                _store.ensure_lists(cfg.stores, cfg.default_list)
            except Exception:  # noqa: BLE001 - settings must not break the store
                pass
        return _store
