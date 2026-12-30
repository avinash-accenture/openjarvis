# ruff: noqa: E501
"""The about-me store: the people, places and responsibilities in your life.

Lives in ``~/.shield/ontology.db`` (mode 0600, on this Mac only). The words
it accepts (types, relations, attributes, areas) are defined in
``vocabulary.toml``, the functional sheet; you can add your own words in
``~/.shield/vocabulary.toml``. Your own entries come from
``~/.shield/about-me.toml`` (``shield about import``).
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import tomllib

_HERE = Path(__file__).parent
_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class OntologyError(ValueError):
    """A word that isn't in the vocabulary, or an entry that can't be read."""


# ---------------------------------------------------------------------------
# The vocabulary (functional sheet)
# ---------------------------------------------------------------------------


@dataclass
class Vocabulary:
    types: Dict[str, str]
    relations: Dict[str, Dict[str, Any]]
    attributes: Dict[str, str]
    areas: Dict[str, str]
    labels: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    def check(self, kind: str, word: str) -> str:
        word = (word or "").strip().lower()
        table = getattr(self, kind)
        if word not in table:
            raise OntologyError(
                f"{word!r} isn't in the vocabulary's [{kind}]. Known: {', '.join(sorted(table))}. "
                "Add it to ~/.shield/vocabulary.toml to use it."
            )
        return word

    def spoken(self) -> Dict[str, str]:
        """{"wife": "spouse_of", "daughter": "child_of", ...}"""
        out: Dict[str, str] = {}
        for name, rel in self.relations.items():
            for word in str(rel.get("spoken", "")).split("|"):
                if word.strip():
                    out[word.strip().lower()] = name
        return out


def _config_dir() -> Path:
    from shield.core.paths import get_config_dir

    return get_config_dir()


def load_vocabulary() -> Vocabulary:
    data = tomllib.loads((_HERE / "vocabulary.toml").read_text(encoding="utf-8"))
    extra_path = _config_dir() / "vocabulary.toml"
    if extra_path.exists():
        extra = tomllib.loads(extra_path.read_text(encoding="utf-8"))
        for key in ("types", "attributes", "areas", "relations"):
            data.setdefault(key, {}).update(extra.get(key, {}))
        for name, rules in extra.get("labels", {}).items():  # yours change or add to ours
            data.setdefault("labels", {}).setdefault(name, {}).update(rules)
    return Vocabulary(
        types={k.lower(): str(v) for k, v in data.get("types", {}).items()},
        relations={k.lower(): dict(v) for k, v in data.get("relations", {}).items()},
        attributes={k.lower(): str(v) for k, v in data.get("attributes", {}).items()},
        areas={k.lower(): str(v) for k, v in data.get("areas", {}).items()},
        labels={k.lower(): dict(v) for k, v in data.get("labels", {}).items()},
    )


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------


@dataclass
class Entity:
    id: int
    type: str
    name: str
    is_me: bool = False
    notes: str = ""


@dataclass
class Fact:
    attribute: str
    value: str = ""
    at_time: str = ""
    days: str = ""
    place: str = ""
    # Set for one day or a few (a half day, a break): overrides the usual fact.
    valid_from: str = ""
    valid_to: str = ""
    # Where it came from: its line in about-me.toml and who wrote it
    # ("you", or "sam:2026-12-21" for an addition you approved).
    line: int = field(default=0, compare=False)
    by: str = field(default="you", compare=False)
    entity: str = field(default="", compare=False)  # whose fact it is

    @property
    def dated(self) -> bool:
        return bool(self.valid_from)

    def covers(self, day: date) -> bool:
        if not self.valid_from:
            return True
        return self.valid_from <= day.isoformat() <= (self.valid_to or self.valid_from)


@dataclass
class Responsibility:
    id: int
    title: str
    owner: str = ""
    for_whom: str = ""
    area: str = ""
    cadence: str = "once"
    days: str = ""
    at_time: str = ""
    due: str = ""
    importance: str = "normal"
    notes: str = ""
    place: str = ""
    line: int = field(default=0, compare=False)
    by: str = field(default="you", compare=False)


@dataclass
class EntryRef:
    """A person or place entry itself, as a source ("Child Name (person)")."""

    what: str
    line: int = 0
    by: str = "you"


@dataclass
class Profile:
    entity: Entity
    aliases: List[str] = field(default_factory=list)
    relations: List[Tuple[str, Entity]] = field(default_factory=list)  # (predicate, other)
    facts: List[Fact] = field(default_factory=list)


def days_match(days: str, day: date) -> bool:
    """"" (every day), "Mon-Fri", "Sat", "Mon,Wed,Fri", "weekdays", "weekends"."""
    text = (days or "").strip().lower()
    if not text or text in ("daily", "every day"):
        return True
    if text == "weekdays":
        return day.weekday() < 5
    if text == "weekends":
        return day.weekday() >= 5
    today = day.weekday()
    for part in re.split(r"[,\s]+", text):
        if "-" in part:
            a, b = (p[:3] for p in part.split("-", 1))
            if a in _DAYS and b in _DAYS:
                lo, hi = _DAYS.index(a), _DAYS.index(b)
                if (lo <= today <= hi) if lo <= hi else (today >= lo or today <= hi):
                    return True
        elif part[:3] in _DAYS and _DAYS.index(part[:3]) == today:
            return True
    return False


# ---------------------------------------------------------------------------
# The store
# ---------------------------------------------------------------------------


class OntologyStore:
    def __init__(self, db_path: Optional[Path] = None, vocabulary: Optional[Vocabulary] = None):
        self.db_path = Path(db_path or _config_dir() / "ontology.db")
        if str(self.db_path) != ":memory:":  # in memory when about-me is encrypted
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            if not self.db_path.exists():
                os.close(os.open(self.db_path, os.O_WRONLY | os.O_CREAT, 0o600))
            os.chmod(self.db_path, 0o600)
        self.vocab = vocabulary or load_vocabulary()
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript((_HERE / "schema.sql").read_text(encoding="utf-8"))
        self._migrate()

    def _migrate(self) -> None:
        """Columns added after a store was first made."""
        added = {
            "responsibilities": [("place_id", "INTEGER REFERENCES entities(id) ON DELETE SET NULL")],
            "entities": [], "relations": [], "facts": [],
        }
        for table, extra in added.items():
            columns = {row["name"] for row in self._conn.execute(f"PRAGMA table_info({table})")}
            for name, kind in extra + [("line", "INTEGER NOT NULL DEFAULT 0"), ("added_by", "TEXT NOT NULL DEFAULT 'you'")]:
                if name not in columns:
                    with self._lock, self._conn:
                        self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")

    def close(self) -> None:
        self._conn.close()

    # -- writing -------------------------------------------------------------

    def entity(self, type_: str, name: str, *, is_me: bool = False, notes: str = "", source: str = "you",
               line: int = 0, by: str = "you") -> Entity:
        """Find or create the entity *name* of *type_*."""
        type_ = self.vocab.check("types", type_)
        name = (name or "").strip()
        if not name:
            raise OntologyError("A name is needed.")
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT * FROM entities WHERE type = ? AND name = ? COLLATE NOCASE", (type_, name)
            ).fetchone()
            if is_me:
                self._conn.execute("UPDATE entities SET is_me = 0 WHERE is_me = 1")
            if row is None:
                cur = self._conn.execute(
                    "INSERT INTO entities (type, name, is_me, notes, line, added_by) VALUES (?, ?, ?, ?, ?, ?)",
                    (type_, name, int(is_me), notes, line, by),
                )
                entity_id = int(cur.lastrowid)
            else:
                entity_id = int(row["id"])
                self._conn.execute(
                    "UPDATE entities SET is_me = MAX(is_me, ?), notes = CASE WHEN ? = '' THEN notes ELSE ? END, "
                    "updated = datetime('now') WHERE id = ?",
                    (int(is_me), notes, notes, entity_id),
                )
        return self.get(entity_id)

    def alias(self, entity: Entity, alias: str, *, kind: str = "name", source: str = "you", trusted: bool = True) -> None:
        alias = (alias or "").strip()
        if not alias:
            return
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO aliases (entity_id, alias, kind, trusted, source) VALUES (?, ?, ?, ?, ?)",
                (entity.id, alias, kind, int(trusted), source),
            )

    def relate(self, subject: Entity, predicate: str, obj: Entity, *, source: str = "you", notes: str = "",
               line: int = 0, by: str = "you") -> None:
        predicate = self.vocab.check("relations", predicate)
        rel = self.vocab.relations[predicate]
        for who, expected in ((subject, rel.get("subject")), (obj, rel.get("object"))):
            if expected and who.type != expected:
                raise OntologyError(f"{predicate} links a {rel.get('subject')} to a {rel.get('object')}; {who.name} is a {who.type}.")
        links = [(subject, predicate, obj)]
        if rel.get("symmetric"):
            links.append((obj, predicate, subject))
        elif rel.get("inverse"):
            links.append((obj, str(rel["inverse"]).lower(), subject))
        with self._lock, self._conn:
            for a, p, b in links:
                self._conn.execute(
                    "INSERT OR IGNORE INTO relations (subject_id, predicate, object_id, notes, source, line, added_by) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (a.id, p, b.id, notes, source, line, by),
                )

    def fact(self, entity: Entity, attribute: str, value: str = "", *, at_time: str = "", days: str = "",
             place: Optional[Entity] = None, source: str = "you", valid_from: str = "", valid_to: str = "",
             line: int = 0, by: str = "you") -> None:
        attribute = self.vocab.check("attributes", attribute)
        if at_time and not re.fullmatch(r"\d{1,2}:\d{2}", at_time.strip()):
            raise OntologyError(f"Times are 24-hour HH:MM, e.g. 07:42 (got {at_time!r}).")
        for text in (valid_from, valid_to):
            if text:
                try:
                    date.fromisoformat(text)
                except ValueError:
                    raise OntologyError(f"Dates are YYYY-MM-DD, e.g. 2026-12-23 (got {text!r}).") from None
        if valid_to and valid_to < valid_from:
            raise OntologyError(f"{valid_to} is before {valid_from}.")
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO facts (entity_id, attribute, value, at_time, days, place_id, source, valid_from, valid_to, "
                "line, added_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (entity.id, attribute, value, at_time.strip(), days, place.id if place else None, source,
                 valid_from, valid_to, line, by),
            )

    def responsibility(self, title: str, *, owner: Optional[Entity] = None, for_whom: Optional[Entity] = None,
                       area: str = "", cadence: str = "once", days: str = "", at_time: str = "", due: str = "",
                       importance: str = "normal", notes: str = "", source: str = "you",
                       place: Optional[Entity] = None, line: int = 0, by: str = "you") -> None:
        if area:
            area = self.vocab.check("areas", area)
        cadence = normalise_cadence(cadence)
        if re.fullmatch(r"(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?s?", cadence):
            raise OntologyError(f"cadence is how often, not the day: use cadence = \"weekly\" and days = \"{cadence[:3].title()}\".")
        if cadence not in CADENCES:
            raise OntologyError("cadence is once, daily, weekdays, weekly, biweekly, monthly, quarterly, "
                                "twice_yearly or yearly.")
        if cadence in ("quarterly", "twice_yearly"):
            dates = due_dates(due)
            if not dates:
                raise OntologyError(f"{cadence} needs due = a date it happens on (YYYY-MM-DD), or several: "
                                    "due = \"2027-02-01, 2027-09-01\".")
            if cadence == "twice_yearly" and len(dates) > 2:
                raise OntologyError("twice_yearly takes one date (then every 6 months) or two dates.")
        if cadence == "biweekly":
            try:
                date.fromisoformat(due)
            except ValueError:
                raise OntologyError("biweekly needs due = a date it happens on (YYYY-MM-DD); it repeats every 2 weeks from there.") from None
        if importance not in ("critical", "high", "normal", "low"):
            raise OntologyError("importance is critical, high, normal or low.")
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO responsibilities (title, owner_id, for_id, area, cadence, days, at_time, due, importance, notes, source, place_id, "
                "line, added_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (title, owner.id if owner else None, for_whom.id if for_whom else None, area, cadence, days,
                 at_time, due, importance, notes, source, place.id if place else None, line, by),
            )

    def forget_source(self, source: str) -> None:
        """Remove everything an import added, before importing again."""
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM facts WHERE source = ?", (source,))
            self._conn.execute("DELETE FROM relations WHERE source = ?", (source,))
            self._conn.execute("DELETE FROM aliases WHERE source = ?", (source,))
            self._conn.execute("DELETE FROM responsibilities WHERE source = ?", (source,))
            self._conn.execute(
                "DELETE FROM entities WHERE id NOT IN (SELECT entity_id FROM aliases) "
                "AND id NOT IN (SELECT subject_id FROM relations) AND id NOT IN (SELECT object_id FROM relations) "
                "AND id NOT IN (SELECT entity_id FROM facts)"
            )

    # -- reading -------------------------------------------------------------

    def _entity(self, row: sqlite3.Row) -> Entity:
        return Entity(int(row["id"]), row["type"], row["name"], bool(row["is_me"]), row["notes"])

    def get(self, entity_id: int) -> Entity:
        row = self._conn.execute("SELECT * FROM entities WHERE id = ?", (entity_id,)).fetchone()
        if row is None:
            raise OntologyError(f"No entity {entity_id}.")
        return self._entity(row)

    def me(self) -> Optional[Entity]:
        row = self._conn.execute("SELECT * FROM entities WHERE is_me = 1").fetchone()
        return self._entity(row) if row else None

    def entities(self, type_: str = "") -> List[Entity]:
        sql, args = "SELECT * FROM entities", ()
        if type_:
            sql, args = sql + " WHERE type = ?", (type_,)
        return [self._entity(r) for r in self._conn.execute(sql + " ORDER BY is_me DESC, type, name", args)]

    def names(self) -> List[Tuple[str, Entity]]:
        """Every way to say every entity, longest first (for matching text)."""
        out = [(e.name, e) for e in self.entities()]
        for row in self._conn.execute(
            "SELECT a.alias, e.* FROM aliases a JOIN entities e ON e.id = a.entity_id WHERE a.trusted = 1"
        ):
            out.append((row["alias"], self._entity(row)))
        # A person's first name ("Maya" for "Maya P Example"), when no one
        # else is called that.
        taken = {name.lower() for name, _ in out}
        first: Dict[str, List[Entity]] = {}
        for e in self.entities("person"):
            parts = e.name.split()
            if len(parts) > 1 and len(parts[0]) > 1:
                first.setdefault(parts[0].lower(), []).append(e)
        for word, people in first.items():
            if len(people) == 1 and word not in taken and word not in ("i", "me", "my"):
                out.append((people[0].name.split()[0], people[0]))
        return sorted(out, key=lambda pair: -len(pair[0]))

    def related(self, entity: Entity, predicate: str) -> List[Entity]:
        rows = self._conn.execute(
            "SELECT e.* FROM relations r JOIN entities e ON e.id = r.object_id WHERE r.subject_id = ? AND r.predicate = ?",
            (entity.id, predicate),
        )
        return [self._entity(r) for r in rows]

    def with_relation_to(self, entity: Entity, predicate: str) -> List[Entity]:
        """Everyone X such that X <predicate> entity (e.g. X spouse_of me)."""
        rows = self._conn.execute(
            "SELECT e.* FROM relations r JOIN entities e ON e.id = r.subject_id WHERE r.object_id = ? AND r.predicate = ?",
            (entity.id, predicate),
        )
        return [self._entity(r) for r in rows]

    def facts(self, entity: Entity, attribute: str = "", on: Optional[date] = None) -> List[Fact]:
        """The usual facts; with *on*, that day's: a special day's facts
        replace the usual ones for the attributes it sets."""
        found = self._all_facts(entity, attribute)
        usual = [f for f in found if not f.dated]
        if on is None:
            return _cite(usual)
        special = [f for f in found if f.dated and f.covers(on)]
        replaced = {f.attribute for f in special}
        # A special day's time is the usual one shifted: both are sources.
        _cite([f for f in usual if f.attribute in replaced])
        return _cite(sorted([f for f in usual if f.attribute not in replaced] + special,
                            key=lambda f: (f.attribute, f.at_time)))

    def dated_facts(self, entity: Entity, start: date, end: date) -> List[Fact]:
        """Special-day facts overlapping [start, end]."""
        lo, hi = start.isoformat(), end.isoformat()
        return _cite([f for f in self._all_facts(entity) if f.dated and f.valid_from <= hi and (f.valid_to or f.valid_from) >= lo])

    def _all_facts(self, entity: Entity, attribute: str = "") -> List[Fact]:
        sql = ("SELECT f.*, p.name AS place, e.name AS owner FROM facts f LEFT JOIN entities p ON p.id = f.place_id "
               "JOIN entities e ON e.id = f.entity_id WHERE f.entity_id = ? AND f.trusted = 1")
        args: tuple = (entity.id,)
        if attribute:
            sql, args = sql + " AND f.attribute = ?", args + (attribute,)
        return [Fact(r["attribute"], r["value"], r["at_time"], r["days"], r["place"] or "", r["valid_from"], r["valid_to"],
                     r["line"], r["added_by"], r["owner"])
                for r in self._conn.execute(sql + " ORDER BY f.valid_from, f.attribute, f.at_time", args)]

    def profile(self, entity: Entity) -> Profile:
        aliases = [r["alias"] for r in self._conn.execute(
            "SELECT alias FROM aliases WHERE entity_id = ? AND trusted = 1 ORDER BY alias", (entity.id,))]
        relations = [(r["predicate"], self._entity(r)) for r in self._conn.execute(
            "SELECT r.predicate, e.* FROM relations r JOIN entities e ON e.id = r.object_id "
            "WHERE r.subject_id = ? ORDER BY r.predicate, e.name", (entity.id,))]
        line, by = self.entity_source(entity)
        _cite([EntryRef(f"{entity.name} ({entity.type})", line, by)])
        return Profile(entity, aliases, relations, self.facts(entity))

    def responsibilities(self, day: Optional[date] = None, owner: Optional[Entity] = None) -> List[Responsibility]:
        rows = self._conn.execute(
            "SELECT r.*, o.name AS owner_name, f.name AS for_name, p.name AS place_name FROM responsibilities r "
            "LEFT JOIN entities o ON o.id = r.owner_id LEFT JOIN entities f ON f.id = r.for_id "
            "LEFT JOIN entities p ON p.id = r.place_id "
            "WHERE r.status = 'active' ORDER BY CASE r.importance WHEN 'critical' THEN 0 WHEN 'high' THEN 1 "
            "WHEN 'normal' THEN 2 ELSE 3 END, r.at_time, r.title"
        ).fetchall()
        out = []
        for r in rows:
            if owner is not None and r["owner_id"] not in (None, owner.id):
                continue
            if day is not None and not _due_on(r, day):
                continue
            out.append(Responsibility(int(r["id"]), r["title"], r["owner_name"] or "", r["for_name"] or "", r["area"],
                                      r["cadence"], r["days"], r["at_time"], r["due"], r["importance"], r["notes"],
                                      r["place_name"] or "", r["line"], r["added_by"]))
        return _cite(out)

    def relation_sources(self, subject: Entity, predicate: str, obj: Entity) -> Tuple[int, str]:
        row = self._conn.execute("SELECT line, added_by FROM relations WHERE subject_id = ? AND predicate = ? AND object_id = ?",
                                 (subject.id, predicate, obj.id)).fetchone()
        return (int(row["line"]), row["added_by"]) if row else (0, "you")

    def entity_source(self, entity: Entity) -> Tuple[int, str]:
        row = self._conn.execute("SELECT line, added_by FROM entities WHERE id = ?", (entity.id,)).fetchone()
        return (int(row["line"]), row["added_by"]) if row else (0, "you")

    # -- understanding text ----------------------------------------------------

    def resolve(self, text: str) -> Optional[Entity]:
        """The entity *text* names: a name, an alias, "me", or "my wife"."""
        if (text or "").strip().lower() in ("me", "myself", "i"):
            return self.me()
        found = self.mentioned(text)
        return found[0] if found else None

    def mentioned(self, text: str) -> List[Entity]:
        """Entities named in *text*, in order of appearance."""
        lowered = f" {(text or '').lower()} "
        hits: List[Tuple[int, Entity]] = []
        taken: List[Tuple[int, int]] = []
        for name, entity in self.names():
            for m in re.finditer(rf"(?<![\w']){re.escape(name.lower())}(?:'s)?(?![\w])", lowered):
                span = (m.start(), m.end())
                if any(a < span[1] and span[0] < b for a, b in taken):
                    continue
                taken.append(span)
                hits.append((m.start(), entity))
        me = self.me()
        if me is not None:
            spoken = self.vocab.spoken()
            for m in re.finditer(r"\bmy\s+(\w+)", lowered):
                predicate = spoken.get(m.group(1).rstrip("s'"))
                if predicate and not any(a <= m.start() < b for a, b in taken):
                    for other in self.with_relation_to(me, predicate):
                        hits.append((m.start(), other))
        seen, ordered = set(), []
        for _, entity in sorted(hits, key=lambda h: h[0]):
            if entity.id not in seen:
                seen.add(entity.id)
                ordered.append(entity)
        return ordered


# -- which entries an answer used (for "where did you get that?") ------------

_CITED: ContextVar[Optional[list]] = ContextVar("shield_ontology_cited", default=None)


def _cite(items: list) -> list:
    bucket = _CITED.get()
    if bucket is not None:
        for item in items:
            if item not in bucket and getattr(item, "line", 0):
                bucket.append(item)
    return items


@contextmanager
def citing() -> Iterator[list]:
    """Collect the facts and responsibilities read inside the block."""
    bucket: list = []
    token = _CITED.set(bucket)
    try:
        yield bucket
    finally:
        _CITED.reset(token)


CADENCES = ("once", "daily", "weekdays", "weekly", "biweekly", "monthly", "quarterly", "twice_yearly", "yearly")
_CADENCE_ALIASES = {
    "twice a year": "twice_yearly", "twice-yearly": "twice_yearly", "twice yearly": "twice_yearly",
    "semiannual": "twice_yearly", "semi-annual": "twice_yearly", "semiannually": "twice_yearly",
    "half-yearly": "twice_yearly", "half yearly": "twice_yearly", "biannual": "twice_yearly",
    "every 3 months": "quarterly", "every three months": "quarterly",
    "annual": "yearly", "annually": "yearly", "every year": "yearly", "every month": "monthly",
}


def normalise_cadence(cadence: str) -> str:
    cadence = (cadence or "once").strip().lower()
    return _CADENCE_ALIASES.get(cadence, cadence)


def due_dates(due: str) -> List[date]:
    """The dates in *due*: one, or several separated by commas ("2027-02-01, 2027-09-01")."""
    out = []
    for part in re.split(r"[,;]|\band\b", due or ""):
        try:
            out.append(date.fromisoformat(part.strip()))
        except ValueError:
            continue
    return out


def _on_day(wanted: int, day: date) -> bool:
    """*wanted* day of the month; the 29th-31st fall on the last day of shorter months."""
    return min(wanted, _last_day(day)) == day.day


def _due_on(row: sqlite3.Row, day: date) -> bool:
    cadence = row["cadence"]
    due = (row["due"] or "").strip()
    if cadence == "once":
        return due == day.isoformat()
    if cadence == "daily":
        return True
    if cadence == "weekdays":
        return day.weekday() < 5 and days_match(row["days"], day)
    if cadence == "weekly":
        return days_match(row["days"], day) if row["days"] else False
    if cadence == "biweekly":
        try:
            start = date.fromisoformat(due)
        except ValueError:
            return False
        return day >= start and (day - start).days % 14 == 0
    dates = due_dates(due)
    if cadence == "monthly":
        if dates:
            return any(_on_day(d.day, day) for d in dates)
        return due[-2:].isdigit() and _on_day(int(due[-2:]), day)  # due = "15"
    if cadence in ("quarterly", "twice_yearly", "yearly"):
        step = {"quarterly": 3, "twice_yearly": 6, "yearly": 12}[cadence]
        if not dates and len(due) == 5 and due[2] == "-":  # due = "02-01"
            try:
                dates = [date(2000, int(due[:2]), int(due[3:]))]
            except ValueError:
                return False
        if cadence != "yearly" and len(dates) > 1:
            step = 12  # several dates given: each one once a year
        # Feb 29 (or the 31st in step months) falls on the month's last day.
        return any((day.month - d.month) % step == 0 and _on_day(d.day, day) for d in dates)
    return False


def _last_day(day: date) -> int:
    import calendar

    return calendar.monthrange(day.year, day.month)[1]


_store: Optional[OntologyStore] = None
_store_lock = threading.Lock()


def get_store() -> OntologyStore:
    global _store
    with _store_lock:
        from shield.ontology import aboutfile

        # Encrypted about-me: keep its database in memory only (rebuilt from
        # the encrypted file on start), so the same details aren't on disk.
        path = Path(":memory:") if aboutfile.encrypted() else _config_dir() / "ontology.db"
        fresh = _store is None or _store.db_path != path
        if fresh:
            _store = OntologyStore(path)
        store = _store
    if fresh and str(path) == ":memory:":
        # An encrypted about-me lives only in memory: a new process (a
        # `shield ...` command, not just the server) loads it here, or it
        # would see no people, schools or calendars at all.
        try:
            from shield.ontology.importer import import_file

            import_file(store=store)
        except Exception:  # noqa: BLE001 - the caller still gets a store; `shield about status` explains
            logging.getLogger(__name__).debug("Loading the encrypted about-me failed", exc_info=True)
    return store
