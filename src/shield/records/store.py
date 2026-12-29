# ruff: noqa: E501
"""Records store: one SQLite file on this Mac, numbers and notes encrypted.

    $SHIELD_RECORDS_DIR or $SHIELD_HOME/records/records.db   (folder 700, file 600)

Plain columns are what reminders and trip checks need without the key:
kind, whose, country, issue and expiry dates. The document number and notes
are AES-GCM encrypted (``crypto.py``); nothing here returns a number unless
asked for it by id (``reveal``), and the API never asks.

Every add, change and removal is logged in ``changes`` (what and when, never
the values).
"""

from __future__ import annotations

import os
import sqlite3
import threading
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional

from shield.records import crypto

KINDS: Dict[str, str] = {
    "passport": "Passport",
    "us_visa": "US visa stamp",
    "i94": "I-94 (authorized stay)",
    "i797": "I-797 approval notice",
    "ead": "Work permit (EAD)",
    "advance_parole": "Advance parole (I-131 / I-512)",
    "green_card": "Green card",
    "canada_visa": "Canada visitor visa",
    "eta": "Electronic travel authorization (eTA/ESTA)",
    "drivers_license": "Driver's license",
    "state_id": "State ID",
    "global_entry": "Global Entry / trusted traveler",
    "oci": "OCI card",
    "i140": "I-140 immigrant petition",
    "i485": "I-485 green card application",
    "other": "Other document",
}
_ALIASES = {"visa": "us_visa", "us visa": "us_visa", "i-94": "i94", "i 94": "i94", "i-797": "i797",
            "canada visa": "canada_visa", "canadian visa": "canada_visa", "trv": "canada_visa",
            "license": "drivers_license", "driver license": "drivers_license", "drivers license": "drivers_license",
            "driver's license": "drivers_license", "dl": "drivers_license", "esta": "eta",
            "work permit": "ead", "advance parole": "advance_parole", "i-512": "advance_parole", "i512": "advance_parole", "pr card": "green_card", "tsa precheck": "global_entry", "nexus": "global_entry"}

DEFAULT_REMIND = "6,3,1"  # months before expiry


class RecordsError(ValueError):
    pass


def kind_of(text: str) -> str:
    key = (text or "").strip().lower().replace("_", " ")
    key = _ALIASES.get(key, key.replace(" ", "_"))
    if key not in KINDS:
        raise RecordsError(f"Unknown kind {text!r}. Kinds: {', '.join(KINDS)}.")
    return key


@dataclass
class Document:
    id: int
    kind: str
    whose: str
    country: str
    label: str
    issued: str
    expires: str
    remind: str
    has_number: bool
    has_notes: bool
    updated: str
    priority_date: str = ""  # I-140: the priority date
    category: str = ""  # I-140: EB-1, EB-2 or EB-3

    @property
    def name(self) -> str:
        return self.label or KINDS.get(self.kind, self.kind)

    def expires_on(self) -> Optional[date]:
        try:
            return date.fromisoformat(self.expires)
        except ValueError:
            return None

    def to_dict(self) -> dict:
        """Safe to show: no number, no notes."""
        out = asdict(self)
        out["name"] = self.name
        return out


def folder() -> Path:
    env = os.environ.get("SHIELD_RECORDS_DIR")
    if env:
        return Path(env).expanduser().resolve()
    from shield.core.paths import get_config_dir

    return get_config_dir() / "records"


def _date(value: str, what: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise RecordsError(f"{what} must be a date like 2028-03-31, not {value!r}.") from None


def _category(value: str) -> str:
    """EB-1, EB-2 or EB-3 ("eb2", "EB 2", "2nd" all work)."""
    value = (value or "").strip()
    if not value:
        return ""
    import re

    m = re.fullmatch(r"(?i)(?:eb[\s-]?)?([1-5])(?:st|nd|rd|th)?", value)
    if not m:
        raise RecordsError(f"category must be EB-1, EB-2, EB-3, EB-4 or EB-5, not {value!r}.")
    return f"EB-{m.group(1)}"


def _remind(value: str) -> str:
    value = (value or DEFAULT_REMIND).replace(" ", "")
    try:
        months = sorted({int(m) for m in value.split(",") if m}, reverse=True)
    except ValueError:
        raise RecordsError("remind is months before expiry, e.g. \"6,3,1\".") from None
    if not months or any(m < 0 or m > 24 for m in months):
        raise RecordsError("remind months must be between 0 and 24.")
    return ",".join(str(m) for m in months)


class RecordsStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.dir = Path(path).parent if path else folder()
        self.path = Path(path) if path else self.dir / "records.db"
        self.dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.dir, 0o700)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        os.chmod(self.path, 0o600)
        self._conn.row_factory = sqlite3.Row
        with self._conn:
            self._conn.executescript("""
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, whose TEXT NOT NULL DEFAULT 'me',
                    country TEXT NOT NULL DEFAULT '', label TEXT NOT NULL DEFAULT '',
                    issued TEXT NOT NULL DEFAULT '', expires TEXT NOT NULL DEFAULT '',
                    remind TEXT NOT NULL DEFAULT '6,3,1',
                    number_enc TEXT NOT NULL DEFAULT '', notes_enc TEXT NOT NULL DEFAULT '',
                    created TEXT NOT NULL, updated TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS checklist (
                    whose TEXT NOT NULL, item TEXT NOT NULL, status TEXT NOT NULL, updated TEXT NOT NULL,
                    PRIMARY KEY (whose, item));
                CREATE TABLE IF NOT EXISTS changes (
                    id INTEGER PRIMARY KEY, at TEXT NOT NULL, action TEXT NOT NULL,
                    document_id INTEGER, what TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS reminders_sent (
                    document_id INTEGER NOT NULL, expires TEXT NOT NULL, months INTEGER NOT NULL,
                    at TEXT NOT NULL, PRIMARY KEY (document_id, expires, months));
            """)
            have = {r["name"] for r in self._conn.execute("PRAGMA table_info(documents)")}
            for column in ("priority_date", "category"):  # added for I-140s; older databases get them here
                if column not in have:
                    self._conn.execute(f"ALTER TABLE documents ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")

    # -- writes ---------------------------------------------------------------------------

    def _log(self, action: str, doc_id: Optional[int], what: str) -> None:
        self._conn.execute("INSERT INTO changes (at, action, document_id, what) VALUES (?, ?, ?, ?)",
                           (datetime.now().isoformat(timespec="seconds"), action, doc_id, what))

    def add(self, kind: str, *, whose: str = "me", country: str = "", label: str = "", issued: str = "",
            expires: str = "", number: str = "", notes: str = "", remind: str = "", priority_date: str = "",
            category: str = "") -> Document:
        kind = kind_of(kind)
        whose = (whose or "me").strip()
        issued, expires, remind = _date(issued, "issued"), _date(expires, "expires"), _remind(remind)
        priority_date, category = _date(priority_date, "priority date"), _category(category)
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO documents (kind, whose, country, label, issued, expires, remind, priority_date, category, created, updated) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (kind, whose, country.strip(), label.strip(), issued, expires, remind, priority_date, category, now, now))
            doc_id = int(cur.lastrowid)
            self._conn.execute("UPDATE documents SET number_enc = ?, notes_enc = ? WHERE id = ?",
                               (crypto.encrypt(self.dir, number.strip(), f"number:{doc_id}"),
                                crypto.encrypt(self.dir, notes.strip(), f"notes:{doc_id}"), doc_id))
            self._log("add", doc_id, f"{KINDS[kind]} for {whose}")
        return self.get(doc_id)

    _FIELDS = ("kind", "whose", "country", "label", "issued", "expires", "remind", "number", "notes", "priority_date", "category")

    def update(self, doc_id: int, **changes: str) -> Document:
        current = self.get(doc_id)
        unknown = set(changes) - set(self._FIELDS)
        if unknown:
            raise RecordsError(f"Can't change {', '.join(sorted(unknown))}; fields: {', '.join(self._FIELDS)}.")
        sets, values = [], []
        for field, value in changes.items():
            if field == "kind":
                value = kind_of(value)
            elif field in ("issued", "expires", "priority_date"):
                value = _date(value, field.replace("_", " "))
            elif field == "category":
                value = _category(value)
            elif field == "remind":
                value = _remind(value)
            elif field in ("number", "notes"):
                sets.append(f"{field}_enc = ?")
                values.append(crypto.encrypt(self.dir, (value or "").strip(), f"{field}:{doc_id}"))
                continue
            else:
                value = (value or "").strip()
            sets.append(f"{field} = ?")
            values.append(value)
        if not sets:
            return current
        sets.append("updated = ?")
        values.append(datetime.now().isoformat(timespec="seconds"))
        with self._lock, self._conn:
            self._conn.execute(f"UPDATE documents SET {', '.join(sets)} WHERE id = ?", (*values, doc_id))
            self._log("update", doc_id, "changed " + ", ".join(sorted(changes)))
        return self.get(doc_id)

    def remove(self, doc_id: int) -> Document:
        doc = self.get(doc_id)
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
            self._conn.execute("DELETE FROM reminders_sent WHERE document_id = ?", (doc_id,))
            self._log("remove", doc_id, f"{KINDS.get(doc.kind, doc.kind)} for {doc.whose}")
        return doc

    # -- reads ----------------------------------------------------------------------------

    @staticmethod
    def _doc(row: sqlite3.Row) -> Document:
        return Document(row["id"], row["kind"], row["whose"], row["country"], row["label"], row["issued"],
                        row["expires"], row["remind"], bool(row["number_enc"]), bool(row["notes_enc"]),
                        row["updated"], row["priority_date"], row["category"])

    def get(self, doc_id: int) -> Document:
        row = self._conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if row is None:
            raise RecordsError(f"No document #{doc_id}.")
        return self._doc(row)

    def documents(self, whose: str = "") -> List[Document]:
        rows = self._conn.execute("SELECT * FROM documents ORDER BY whose, expires = '', expires, id").fetchall()
        docs = [self._doc(r) for r in rows]
        return [d for d in docs if d.whose.casefold() == whose.casefold()] if whose else docs

    def reveal(self, doc_id: int) -> Dict[str, str]:
        """The number and notes of one document, decrypted. CLI only."""
        row = self._conn.execute("SELECT number_enc, notes_enc FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if row is None:
            raise RecordsError(f"No document #{doc_id}.")
        with self._lock, self._conn:
            self._log("reveal", doc_id, "number and notes shown")
        return {"number": crypto.decrypt(self.dir, row["number_enc"], f"number:{doc_id}"),
                "notes": crypto.decrypt(self.dir, row["notes_enc"], f"notes:{doc_id}")}

    def numbers(self) -> List[str]:
        """Every document number, for masking only (never shown or sent)."""
        out = []
        for row in self._conn.execute("SELECT id, number_enc FROM documents WHERE number_enc != ''"):
            try:
                out.append(crypto.decrypt(self.dir, row["number_enc"], f"number:{row['id']}"))
            except Exception:  # noqa: BLE001 - a bad row must not stop masking the rest
                continue
        return [n for n in out if len(n) >= 4]

    # -- the I-485 checklist (what's ready, per person) -------------------------------------

    def checklist(self, whose: str = "") -> Dict[tuple, str]:
        rows = self._conn.execute("SELECT whose, item, status FROM checklist").fetchall()
        return {(r["whose"], r["item"]): r["status"] for r in rows if not whose or r["whose"].casefold() == whose.casefold()}

    def set_checklist(self, whose: str, item: str, status: str) -> None:
        if status not in ("ready", "todo", "not needed"):
            raise RecordsError("status is ready, todo or not needed.")
        with self._lock, self._conn:
            self._conn.execute("INSERT OR REPLACE INTO checklist (whose, item, status, updated) VALUES (?, ?, ?, ?)",
                               (whose, item, status, datetime.now().isoformat(timespec="seconds")))
            self._log("checklist", None, f"{item} for {whose}: {status}")

    def changes(self, limit: int = 50) -> List[sqlite3.Row]:
        return self._conn.execute("SELECT * FROM changes ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def was_reminded(self, doc: Document, months: int) -> bool:
        return self._conn.execute("SELECT 1 FROM reminders_sent WHERE document_id = ? AND expires = ? AND months = ?",
                                  (doc.id, doc.expires, months)).fetchone() is not None

    def mark_reminded(self, doc: Document, months: int) -> None:
        with self._lock, self._conn:
            self._conn.execute("INSERT OR IGNORE INTO reminders_sent VALUES (?, ?, ?, ?)",
                               (doc.id, doc.expires, months, datetime.now().isoformat(timespec="seconds")))


_store: Optional[RecordsStore] = None
_store_lock = threading.Lock()


def get_records() -> RecordsStore:
    global _store
    with _store_lock:
        if _store is None or _store.dir != folder():
            _store = RecordsStore()
        return _store


def exists() -> bool:
    return (folder() / "records.db").exists()
