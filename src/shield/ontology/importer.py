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

from shield.ontology.store import Entity, OntologyError, OntologyStore

SOURCE = "about-me.toml"
_ENTRY_KEYS = {"name", "aliases", "relation", "relations", "notes"}


@dataclass
class ImportResult:
    entities: int = 0
    relations: int = 0
    facts: int = 0
    responsibilities: int = 0
    errors: List[str] = field(default_factory=list)


def about_path() -> Path:
    from shield.core.paths import get_config_dir

    return get_config_dir() / "about-me.toml"


def _load(store: OntologyStore, data: Dict[str, Any], result: ImportResult) -> None:
    vocab = store.vocab
    by_name: Dict[str, Entity] = {}
    pending: List[tuple] = []  # (entity, entry, where)

    def find(name: str, where: str) -> Optional[Entity]:
        key = (name or "").strip().lower()
        if key in ("me", "myself", "i"):
            key = "me"
        hit = by_name.get(key)
        if hit is None:
            result.errors.append(f"{where}: no entry named {name!r} (add it, or check the spelling).")
        return hit

    def add(type_: str, entry: Dict[str, Any], where: str, is_me: bool = False) -> None:
        name = str(entry.get("name", "")).strip()
        if not name:
            result.errors.append(f"{where}: needs a name.")
            return
        try:
            entity = store.entity(type_, name, is_me=is_me, notes=str(entry.get("notes", "")), source=SOURCE)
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
        pending.append((entity, entry, where))

    # Pass 1: every entity, so later entries can refer to earlier or later ones.
    if isinstance(data.get("me"), dict):
        add("person", data["me"], "[me]", is_me=True)
    for type_ in vocab.types:
        for i, entry in enumerate(data.get(type_, []) or [], 1):
            if isinstance(entry, dict):
                add(type_, entry, f"[[{type_}]] #{i}")
    unknown = set(data) - set(vocab.types) - {"me", "fact", "responsibility"}
    for key in sorted(unknown):
        result.errors.append(f"[{key}]: not a type in the vocabulary ({', '.join(sorted(vocab.types))}).")

    # Pass 2: relations and inline facts.
    predicates = sorted(vocab.relations, key=len, reverse=True)
    for entity, entry, where in pending:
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
                store.relate(subject, predicate, obj, source=SOURCE)
                result.relations += 1
            except OntologyError as exc:
                result.errors.append(f"{where}: {exc}")
        for key, value in entry.items():
            if key in _ENTRY_KEYS:
                continue
            _fact(store, entity, key, value, where, find, result)

    # Facts and responsibilities written on their own.
    for i, entry in enumerate(data.get("fact", []) or [], 1):
        where = f"[[fact]] #{i}"
        who = find(str(entry.get("who", "")), where)
        if who is not None:
            _fact(store, who, str(entry.get("attribute", "")), entry, where, find, result)
    for i, entry in enumerate(data.get("responsibility", []) or [], 1):
        where = f"[[responsibility]] #{i}"
        owner = find(str(entry["owner"]), where) if entry.get("owner") else None
        for_whom = find(str(entry["for"]), where) if entry.get("for") else None
        try:
            store.responsibility(
                str(entry.get("title", "")).strip() or "(untitled)", owner=owner, for_whom=for_whom,
                area=str(entry.get("area", "")), cadence=str(entry.get("cadence", "once")),
                days=str(entry.get("days", "")), at_time=str(entry.get("time", "")), due=str(entry.get("due", "")),
                importance=str(entry.get("importance", "normal")), notes=str(entry.get("notes", "")), source=SOURCE,
            )
            result.responsibilities += 1
        except OntologyError as exc:
            result.errors.append(f"{where}: {exc}")


def _fact(store: OntologyStore, entity: Entity, attribute: str, value: Any, where: str, find, result: ImportResult) -> None:  # noqa: ANN001
    if isinstance(value, list):
        # role = ["Engineering manager", "Primary contact for school", ...]:
        # each item is its own fact.
        for item in value:
            _fact(store, entity, attribute, item, where, find, result)
        return
    if isinstance(value, dict):
        text, at_time, days = str(value.get("value", "")), str(value.get("time", "")), str(value.get("days", ""))
        place = find(str(value["place"]), where) if value.get("place") else None
    else:
        text, at_time, days, place = str(value), "", "", None
    try:
        store.fact(entity, attribute, text, at_time=at_time, days=days, place=place, source=SOURCE)
        result.facts += 1
    except OntologyError as exc:
        result.errors.append(f"{where}: {exc}")


def import_file(path: Optional[Path] = None, store: Optional[OntologyStore] = None) -> ImportResult:
    """Check *path*, then load it into *store* (the real one by default)."""
    path = Path(path or about_path())
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ImportResult(errors=[f"{path} doesn't exist yet: run shield about init."])
    except tomllib.TOMLDecodeError as exc:
        return ImportResult(errors=[f"{path.name} isn't valid TOML: {exc}"])

    with tempfile.TemporaryDirectory(prefix="shield-about-") as scratch:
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
    _load(store, data, done)
    return done
