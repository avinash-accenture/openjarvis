# ruff: noqa: E501
"""Read ``~/.shield/about-me.toml`` into the about-me store.

The file is checked in full on a scratch copy first; only if every entry
is understood is the real store updated, replacing what the previous
import added (anything SHIELD learned another way is kept).
"""

from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import tomllib

from shield.ontology.store import (
    Entity,
    OntologyError,
    OntologyStore,
    normalise_cadence,
)

SOURCE = "about-me.toml"
_ENTRY_KEYS = {"name", "aliases", "relation", "relations", "notes"}


@dataclass
class ImportResult:
    entities: int = 0
    relations: int = 0
    facts: int = 0
    responsibilities: int = 0
    errors: List[str] = field(default_factory=list)


# The comment Sam writes above each addition you approved.
SAM_HEADER = re.compile(r"^# Added by Sam on (\d{4}-\d{2}-\d{2}) \(you approved it\)$")
_TABLE = re.compile(r"^\s*\[\[\s*([A-Za-z_]+)\s*\]\]\s*(?:#.*)?$")
_SINGLE = re.compile(r"^\s*\[\s*([A-Za-z_]+)\s*\]\s*(?:#.*)?$")


class Locator:
    """Where each entry is in about-me.toml, and who wrote it: you, or Sam
    (an addition you approved, under its "# Added by Sam on" comment)."""

    def __init__(self, text: str = ""):
        self.lines = text.splitlines()
        self.tables: Dict[str, List[int]] = {}  # "fact" -> [line of each [[fact]]]
        self.single: Dict[str, int] = {}  # "me" -> line of [me]
        self.headers: List[int] = []
        self.sam: List[tuple] = []  # (first line, last line, "2026-12-21")
        for n, raw in enumerate(self.lines, 1):
            m = _TABLE.match(raw)
            if m:
                self.tables.setdefault(m.group(1).lower(), []).append(n)
                self.headers.append(n)
                continue
            m = _SINGLE.match(raw)
            if m:
                self.single.setdefault(m.group(1).lower(), n)
                self.headers.append(n)
                continue
            m = SAM_HEADER.match(raw.strip())
            if m:
                end = n
                while end < len(self.lines) and self.lines[end].strip() and not SAM_HEADER.match(self.lines[end].strip()):
                    end += 1
                self.sam.append((n, end, m.group(1)))

    def entry(self, kind: str, index: int = 1) -> int:
        """The line of the *index*-th [[kind]] (1-based), or of [kind]."""
        if kind in self.single and kind not in self.tables:
            return self.single[kind]
        found = self.tables.get(kind, [])
        return found[index - 1] if 0 < index <= len(found) else 0

    def key(self, kind: str, index: int, key: str) -> int:
        """The line of ``key = ...`` inside that entry (else the entry's)."""
        start = self.entry(kind, index)
        if not start:
            return 0
        end = next((h for h in self.headers if h > start), len(self.lines) + 1)
        pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
        return next((n for n in range(start + 1, end) if pattern.match(self.lines[n - 1])), start)

    def by(self, line: int) -> str:
        for first, last, day in self.sam:
            if first <= line <= last:
                return f"sam:{day}"
        return "you"


def about_path() -> Path:
    from shield.core.paths import get_config_dir

    return get_config_dir() / "about-me.toml"


def _load(store: OntologyStore, data: Dict[str, Any], result: ImportResult, loc: Optional[Locator] = None) -> None:
    vocab = store.vocab
    loc = loc or Locator()

    def at(kind: str, index: int, key: str = "") -> Dict[str, Any]:
        line = loc.key(kind, index, key) if key else loc.entry(kind, index)
        return {"line": line, "by": loc.by(line)}

    by_name: Dict[str, Entity] = {}
    pending: List[tuple] = []  # (entity, entry, where, (kind, index))

    def find(name: str, where: str) -> Optional[Entity]:
        key = (name or "").strip().lower()
        if key in ("me", "myself", "i"):
            key = "me"
        hit = by_name.get(key)
        if hit is None:
            result.errors.append(f"{where}: no entry named {name!r} (add it, or check the spelling).")
        return hit

    def add(type_: str, entry: Dict[str, Any], where: str, is_me: bool = False, spot: tuple = ("", 0)) -> None:
        name = str(entry.get("name", "")).strip()
        if not name:
            result.errors.append(f"{where}: needs a name.")
            return
        try:
            entity = store.entity(type_, name, is_me=is_me, notes=str(entry.get("notes", "")), source=SOURCE, **at(*spot))
        except OntologyError as exc:
            result.errors.append(f"{where}: {exc}")
            return
        result.entities += 1
        by_name[name.lower()] = entity
        if is_me:
            by_name["me"] = entity
        for alias in entry.get("aliases", []) or []:
            store.alias(entity, str(alias), kind="relation" if str(alias).lower().startswith("my ") else "name", source=SOURCE)
            by_name.setdefault(str(alias).lower(), entity)
        pending.append((entity, entry, where, spot))

    # Pass 1: every entity, so later entries can refer to earlier or later ones.
    if isinstance(data.get("me"), dict):
        add("person", data["me"], "[me]", is_me=True, spot=("me", 1))
    for type_ in vocab.types:
        for i, entry in enumerate(data.get(type_, []) or [], 1):
            if isinstance(entry, dict):
                add(type_, entry, f"[[{type_}]] #{i}", spot=(type_, i))
    unknown = set(data) - set(vocab.types) - {"me", "fact", "responsibility", "special_day", "wish"}
    from shield.planning.prefs import (
        check_wish,  # the travel wishlist is read by shield.planning
    )

    for i, entry in enumerate(data.get("wish", []) or [], 1):
        for problem in check_wish(entry) if isinstance(entry, dict) else ["should be a [[wish]] entry"]:
            result.errors.append(f"[[wish]] #{i}: {problem}")
    for key in sorted(unknown):
        result.errors.append(f"[{key}]: not a type in the vocabulary ({', '.join(sorted(vocab.types))}).")

    # Pass 2: relations and inline facts.
    predicates = sorted(vocab.relations, key=len, reverse=True)
    for entity, entry, where, spot in pending:
        rel_key = "relation" if "relation" in entry else "relations"
        clauses = entry.get("relation", entry.get("relations", ""))
        if isinstance(clauses, str):
            clauses = [c for c in re.split(r"[,;]", clauses) if c.strip()]
        for clause in clauses:
            words = f" {clause.strip()} "
            predicate = next((p for p in predicates if f" {p} " in words), None)
            if predicate is None:
                result.errors.append(f"{where}: {clause.strip()!r} has no relation from the vocabulary ({', '.join(sorted(vocab.relations))}).")
                continue
            left, right = (part.strip() for part in words.split(f" {predicate} ", 1))
            subject = entity if left in ("", "this") else find(left, where)
            obj = entity if right in ("", "this") else find(right, where)
            if subject is None or obj is None:
                continue
            try:
                store.relate(subject, predicate, obj, source=SOURCE, **at(*spot, rel_key))
                result.relations += 1
            except OntologyError as exc:
                result.errors.append(f"{where}: {exc}")
        for key, value in entry.items():
            if key in _ENTRY_KEYS:
                continue
            _fact(store, entity, key, value, where, find, result, at(*spot, key))

    # Facts and responsibilities written on their own.
    for i, entry in enumerate(data.get("fact", []) or [], 1):
        where = f"[[fact]] #{i}"
        # who = "Maya", or a list: who = ["me", "Jordan", "Maya"] for all three.
        names = entry.get("who", "")
        for name in names if isinstance(names, list) else [names]:
            who = find(str(name), where)
            if who is not None:
                _fact(store, who, str(entry.get("attribute", "")), entry, where, find, result, at("fact", i))
    for i, entry in enumerate(data.get("special_day", []) or [], 1):
        _special_day(store, entry, f"[[special_day]] #{i}", find, result, at("special_day", i))
    for i, entry in enumerate(data.get("responsibility", []) or [], 1):
        where = f"[[responsibility]] #{i}"
        owner = find(str(entry["owner"]), where) if entry.get("owner") else None
        for_whom = find(str(entry["for"]), where) if entry.get("for") else None
        place = find(str(entry["place"]), where) if entry.get("place") else None
        try:
            store.responsibility(
                str(entry.get("title", "")).strip() or "(untitled)", owner=owner, for_whom=for_whom,
                area=str(entry.get("area", "")), cadence=str(entry.get("cadence", "once")),
                days=str(entry.get("days", "")), at_time=str(entry.get("time", "")), due=_due_text(entry.get("due", "")),
                importance=str(entry.get("importance", "normal")), notes=str(entry.get("notes", "")), source=SOURCE,
                place=place, **at("responsibility", i),
            )
            result.responsibilities += 1
        except OntologyError as exc:
            result.errors.append(f"{where}: {exc}")


_SHIFT = re.compile(r"^([+-])\s*(?:(\d+)\s*h(?:ours?)?)?\s*(?:(\d+)\s*m(?:in(?:utes?)?)?)?$", re.I)
_SPECIAL_KEYS = {"date", "to", "name", "who", "no_school", "notes"}


def shift_time(usual: str, shift: str) -> Optional[str]:
    """"15:35" shifted by "-2h" -> "13:35"; None if *shift* isn't a shift."""
    match = _SHIFT.match(shift.strip())
    if not match or not (match.group(2) or match.group(3)):
        return None
    h, m = (int(x) for x in usual.split(":"))
    delta = int(match.group(2) or 0) * 60 + int(match.group(3) or 0)
    total = h * 60 + m + (delta if match.group(1) == "+" else -delta)
    if not 0 <= total < 24 * 60:
        raise OntologyError(f"{usual} {shift} is outside the day.")
    return f"{total // 60:02d}:{total % 60:02d}"


def _special_day(store: OntologyStore, entry: Dict[str, Any], where: str, find, result: ImportResult,  # noqa: ANN001
                 origin: Optional[Dict[str, Any]] = None) -> None:
    """A half day, a closure, a break: times for those dates only.

    [[special_day]]
    date = "2026-12-23"            # to = "2027-01-02" for a break
    name = "Half day"
    who = "Child Name"             # or a list; default: everyone at a school
    bus_dropoff = "-2h"            # a shift from the usual time, or "13:35"
    no_school = true               # instead, for a day off
    """
    origin = origin or {}
    day = str(entry.get("date", "")).strip()
    until = str(entry.get("to", "")).strip()
    name = str(entry.get("name", "")).strip() or ("No school" if entry.get("no_school") else "Special day")
    if not day:
        result.errors.append(f"{where}: needs a date, e.g. date = \"2026-12-23\".")
        return
    names = entry.get("who")
    if names is None:
        people = [e for e in store.entities("person") if store.related(e, "attends")]
        if not people:
            result.errors.append(f"{where}: say who it's for (who = \"...\").")
            return
    else:
        people = [p for p in (find(str(n), where) for n in (names if isinstance(names, list) else [names])) if p is not None]
    for person in people:
        try:
            store.fact(person, "special_day", name, valid_from=day, valid_to=until, source=SOURCE, **origin)
            result.facts += 1
            if entry.get("no_school"):
                store.fact(person, "no_school", name, valid_from=day, valid_to=until, source=SOURCE, **origin)
                result.facts += 1
            for key, value in entry.items():
                if key in _SPECIAL_KEYS:
                    continue
                attribute = store.vocab.check("attributes", key)
                # The usual time: the person's, or their school's (school hours).
                usual = next((f for owner in [person, *store.related(person, "attends")]
                              for f in store.facts(owner, attribute) if f.at_time), None)
                text = str(value).strip()
                at = None
                if usual is not None:
                    at = shift_time(usual.at_time, text)
                if at is None:
                    if not re.fullmatch(r"\d{1,2}:\d{2}", text):
                        raise OntologyError(
                            f"{key} = {text!r}: use a time like \"13:35\" or a shift like \"-2h\""
                            + ("" if usual else f" (a shift needs {person.name}'s usual {key} time)") + "."
                        )
                    at = text
                place_name = usual.place if usual else ""
                place = store.resolve(place_name) if place_name else None
                store.fact(person, attribute, usual.value if usual else "", at_time=at, place=place,
                           valid_from=day, valid_to=until, source=SOURCE, **origin)
                result.facts += 1
        except OntologyError as exc:
            result.errors.append(f"{where}: {exc}")


def _fact(store: OntologyStore, entity: Entity, attribute: str, value: Any, where: str, find, result: ImportResult,  # noqa: ANN001
          origin: Optional[Dict[str, Any]] = None) -> None:
    origin = origin or {}
    if isinstance(value, list):
        # role = ["Engineering manager", "Primary contact for school", ...]:
        # each item is its own fact.
        for item in value:
            _fact(store, entity, attribute, item, where, find, result, origin)
        return
    if isinstance(value, dict) and isinstance(value.get("value"), list):
        # value = ["Grandma, 555-0103", "Neighbour, 555-0104"]: one fact each.
        for item in value["value"]:
            _fact(store, entity, attribute, {**value, "value": item}, where, find, result, origin)
        return
    if isinstance(value, dict):
        text, at_time, days = str(value.get("value", "")), str(value.get("time", "")), str(value.get("days", ""))
        place = find(str(value["place"]), where) if value.get("place") else None
    else:
        text, at_time, days, place = str(value), "", "", None
    try:
        store.fact(entity, attribute, text, at_time=at_time, days=days, place=place, source=SOURCE, **origin)
        result.facts += 1
    except OntologyError as exc:
        result.errors.append(f"{where}: {exc}")


def import_file(path: Optional[Path] = None, store: Optional[OntologyStore] = None) -> ImportResult:
    """Check *path*, then load it into *store* (the real one by default)."""
    from shield.ontology import aboutfile

    path = Path(path or aboutfile.current_path())
    try:
        text = aboutfile.read(path)
        data = tomllib.loads(text)
    except FileNotFoundError:
        return ImportResult(errors=[f"{path} doesn't exist yet: run shield about init."])
    except tomllib.TOMLDecodeError as exc:
        return ImportResult(errors=[f"{path.name} isn't valid TOML: {exc}"])
    loc = Locator(text)

    with aboutfile.scratch_dir("shield-about-") as scratch:
        trial = OntologyStore(Path(scratch) / "check.db")
        checked = ImportResult()
        _load(trial, data, checked)
        trial.close()
    if checked.errors:
        return checked

    if store is None:
        from shield.ontology.store import get_store

        store = get_store()
    store.forget_source(SOURCE)
    done = ImportResult()
    _load(store, data, done, loc)
    return done


# -- shield about check ---------------------------------------------------------

_FACT_KEYS = {"who", "attribute", "value", "time", "days", "place", "notes"}
def _due_text(due) -> str:  # noqa: ANN001
    """due as written: a date, or a list of dates (due = ["2027-02-01", "2027-09-01"])."""
    if isinstance(due, (list, tuple)):
        return ", ".join(str(d) for d in due)
    return str(due)


_RESPONSIBILITY_KEYS = {"title", "owner", "for", "area", "cadence", "days", "time", "due", "importance", "place", "notes"}


def lint(data: Dict[str, Any], store: OntologyStore) -> List[str]:
    """Things the import accepts but probably aren't what you meant."""
    from datetime import date as _date
    from datetime import timedelta

    from shield.ontology.store import days_match

    warnings: List[str] = []
    for i, entry in enumerate(data.get("fact", []) or [], 1):
        where = f"[[fact]] #{i}"
        for key in sorted(set(entry) - _FACT_KEYS):
            warnings.append(f"{where}: {key!r} isn't used (keys: {', '.join(sorted(_FACT_KEYS))}).")
        if not entry.get("time") and not entry.get("value"):
            warnings.append(f"{where}: has neither a time nor a value.")
    for person in store.entities("person"):
        morning = next((f.at_time for f in store.facts(person, "bus_pickup") if f.at_time), "")
        afternoon = next((f.at_time for f in store.facts(person, "bus_dropoff") if f.at_time), "")
        if morning and afternoon and morning.zfill(5) > afternoon.zfill(5):
            warnings.append(
                f"{person.name}: bus_pickup ({morning}) is later than bus_dropoff ({afternoon}). They look swapped: "
                "bus_pickup is the MORNING bus (picks them up for school), bus_dropoff the AFTERNOON one (drops them "
                "home). Early dismissals move bus_dropoff."
            )
    for i, entry in enumerate(data.get("responsibility", []) or [], 1):
        where = f"[[responsibility]] #{i} ({entry.get('title', '?')})"
        for key in sorted(set(entry) - _RESPONSIBILITY_KEYS):
            warnings.append(f"{where}: {key!r} isn't used (keys: {', '.join(sorted(_RESPONSIBILITY_KEYS))}).")
        cadence = normalise_cadence(str(entry.get("cadence", "once")))
        if cadence == "once" and not entry.get("due"):
            warnings.append(f"{where}: cadence is once (the default) but there's no due date, so it never comes up. "
                            "Add due = \"YYYY-MM-DD\" or a cadence like \"weekdays\".")
        if cadence == "weekly" and not entry.get("days"):
            warnings.append(f"{where}: weekly needs days, e.g. days = \"Wed\".")
        if cadence in ("monthly", "quarterly", "twice_yearly", "yearly") and not entry.get("due"):
            warnings.append(f"{where}: {cadence} needs due (the date it repeats from).")
        if entry.get("days") and not any(days_match(str(entry["days"]), _date(2026, 1, 5) + timedelta(days=d)) for d in range(7)):
            warnings.append(f"{where}: days = {entry['days']!r} doesn't match any day; use Mon-Fri, Sat, Mon,Wed...")
        at = str(entry.get("time", "")).strip()
        if at and not re.fullmatch(r"\d{1,2}:\d{2}", at):
            follows = re.match(r"^([a-z_]+)\s*([+-].*)?$", at)
            offset_ok = follows is not None and (not follows.group(2) or shift_time("12:00", follows.group(2).replace(" ", "")) is not None)
            if follows is None or follows.group(1) not in store.vocab.attributes or not offset_ok:
                warnings.append(f"{where}: time {at!r} is neither HH:MM (24-hour) nor a fact like \"bus_dropoff\" or \"bus_dropoff -10m\".")
            elif not entry.get("for"):
                warnings.append(f"{where}: time = {at!r} follows someone's {at}: say whose with for = \"...\".")
    from shield.ontology.labels import problems

    warnings.extend(problems(store))
    return warnings


def check_file(path: Optional[Path] = None) -> tuple:
    """Load *path* into a scratch store without touching the real one.
    Returns (ImportResult, warnings, store or None); close the store after."""
    from shield.ontology import aboutfile

    path = Path(path or aboutfile.current_path())
    try:
        text = aboutfile.read(path)
        data = tomllib.loads(text)
    except FileNotFoundError:
        return ImportResult(errors=[f"{path} doesn't exist yet: run shield about init."]), [], None
    except tomllib.TOMLDecodeError as exc:
        return ImportResult(errors=[f"{path.name} isn't valid TOML: {exc}"]), [], None
    scratch = Path(tempfile.mkdtemp(prefix="shield-about-check-", dir=aboutfile.private_dir()))
    store = OntologyStore(scratch / "check.db")
    result = ImportResult()
    _load(store, data, result, Locator(text))
    return result, lint(data, store), store
