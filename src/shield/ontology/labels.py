# ruff: noqa: E501
"""Sensitivity labels: what's private, and where it may appear.

Labels are defined in vocabulary.toml ([labels.*]). A label covers people
and places (through their relations, type or areas) and values (through
their attribute: an address, a phone number). Text Sam is about to send
out (a notification on the lock screen, an export you might paste
somewhere) is scanned for the names and values in the about-me store; it
carries their labels and follows the strictest rule among them. Derived
text inherits the labels of what it mentions, like learned context
inheriting the permissions of its sources.

Everything here runs on this Mac; the mapping from placeholders back to
real names never leaves it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from shield.ontology.store import Entity, OntologyStore

_LOCK_ORDER = {"show": 0, "mask": 1, "hide": 2}
_CLOUD_ORDER = {"mask": 0, "never": 1}
_ROLE = {"spouse_of": "your partner", "child_of": "your child", "parent_of": "your parent", "sibling_of": "your sibling"}
_TYPE_WORD = {"person": "someone", "school": "the school", "place": "the usual spot", "organization": "an organisation",
              "store": "a store", "pet": "your pet", "vehicle": "the car"}


@dataclass
class Label:
    name: str
    meaning: str = ""
    types: List[str] = field(default_factory=list)
    relations: List[str] = field(default_factory=list)
    relation_objects: List[str] = field(default_factory=list)
    attributes: List[str] = field(default_factory=list)
    areas: List[str] = field(default_factory=list)
    words: List[str] = field(default_factory=list)
    lock_screen: str = "show"
    cloud: str = "mask"


@dataclass
class Term:
    """A name or value found in text, with the labels it carries."""

    text: str
    labels: Set[str]
    entity: Optional[Entity] = None
    attribute: str = ""


@dataclass
class Masked:
    text: str
    labels: Set[str]
    blocked: bool = False  # a "never leaves" label (cloud) or "hide" (lock screen)
    mapping: Dict[str, str] = field(default_factory=dict)  # placeholder -> original (stays local)


def _words(value) -> List[str]:  # noqa: ANN001
    if isinstance(value, str):
        return [value.lower()] if value else []
    return [str(v).lower() for v in value or []]


def defined(store: OntologyStore) -> Dict[str, Label]:
    out = {}
    for name, rules in store.vocab.labels.items():
        lock = str(rules.get("lock_screen", "show")).lower()
        cloud = str(rules.get("cloud", "mask")).lower()
        out[name] = Label(
            name, str(rules.get("meaning", "")), _words(rules.get("types")), _words(rules.get("relations")),
            _words(rules.get("relation_objects")), _words(rules.get("attributes")), _words(rules.get("areas")),
            _words(rules.get("words")), lock if lock in _LOCK_ORDER else "hide", cloud if cloud in _CLOUD_ORDER else "never",
        )
    return out


def problems(store: OntologyStore) -> List[str]:
    """Labels that use words the vocabulary doesn't define."""
    vocab, found = store.vocab, []
    for label in defined(store).values():
        for kind, words, table in (("types", label.types, vocab.types), ("relations", label.relations, vocab.relations),
                                   ("relation_objects", label.relation_objects, vocab.relations),
                                   ("attributes", label.attributes, vocab.attributes), ("areas", label.areas, vocab.areas)):
            for word in words:
                if word not in table:
                    found.append(f"[labels.{label.name}] {kind}: {word!r} isn't in the vocabulary.")
        raw = vocab.labels.get(label.name, {})
        if str(raw.get("lock_screen", "show")).lower() not in _LOCK_ORDER:
            found.append(f"[labels.{label.name}] lock_screen is show, mask or hide (treated as hide).")
        if str(raw.get("cloud", "mask")).lower() not in _CLOUD_ORDER:
            found.append(f"[labels.{label.name}] cloud is mask or never (treated as never).")
    return found


def entity_labels(store: OntologyStore, entity: Entity, labels: Optional[Dict[str, Label]] = None) -> Set[str]:
    labels = labels if labels is not None else defined(store)
    out = set()
    areas = {r.area for r in store.responsibilities() if entity.name in (r.for_whom, r.place)}
    me = store.me()
    household = {me.id, *(p.id for p in store.related(me, "spouse_of"))} if me is not None else set()
    for label in labels.values():
        if entity.type in label.types or areas & set(label.areas):
            out.add(label.name)
        elif any(other.id in household for rel in label.relations for other in store.related(entity, rel)):
            out.add(label.name)
        elif _has_word(entity.name, label):
            out.add(label.name)
        elif any(store.with_relation_to(entity, rel) for rel in label.relation_objects):
            out.add(label.name)
    return out


# Words that are never someone's name in a sentence, even if an entry or
# alias is called that ("tell me about Rome" stays as it is).
_PRONOUNS = {"i", "me", "my", "mine", "myself", "you", "your", "we", "us", "our", "he", "him", "his", "she", "her",
             "they", "them", "their", "it"}
_EMPTY = {"none", "none known", "n/a", "na", "no", "nothing", "-", "unknown"}


def _has_word(text: str, label: Label) -> bool:
    return any(re.search(rf"(?<![\w]){re.escape(w)}", text.lower()) for w in label.words)


def word_labels(text: str, store: OntologyStore) -> Set[str]:
    """Labels from words alone ("allergic", "prescription")."""
    return {label.name for label in defined(store).values() if label.words and _has_word(text or "", label)}


def terms(store: OntologyStore) -> List[Term]:
    """Every name and labelled value in the store, longest first."""
    labels = defined(store)
    by_entity: Dict[int, Set[str]] = {}
    found: List[Term] = []
    for name, entity in store.names():
        if entity.id not in by_entity:
            by_entity[entity.id] = entity_labels(store, entity, labels)
        if len(name) >= 2 and name.strip().lower() not in _PRONOUNS:
            found.append(Term(name, by_entity[entity.id], entity))
    for entity in store.entities():
        for fact in store.facts(entity):
            carried = {lab.name for lab in labels.values() if fact.attribute in lab.attributes}
            value = (fact.value or "").strip()
            if carried and len(value) >= 3 and value.lower().strip(". ") not in _EMPTY:
                found.append(Term(value, carried, attribute=fact.attribute))
    return sorted(found, key=lambda t: -len(t.text))


def scan(text: str, store: OntologyStore) -> List[Tuple[int, int, Term]]:
    """Non-overlapping (start, end, term) in *text*, in order."""
    lowered = (text or "").lower()
    hits: List[Tuple[int, int, Term]] = []
    for term in terms(store):
        for m in re.finditer(rf"(?<![\w]){re.escape(term.text.lower())}(?![\w])", lowered):
            if not any(a < m.end() and m.start() < b for a, b, _ in hits):
                hits.append((m.start(), m.end(), term))
    return sorted(hits, key=lambda h: h[0])


def _spoken(store: OntologyStore, term: Term) -> str:
    if term.entity is None:
        return f"[{(term.attribute or 'private').replace('_', ' ')}]"
    me = store.me()
    if me is not None and term.entity.id == me.id:
        return "you"
    if me is not None:
        for predicate, word in _ROLE.items():
            if any(other.id == me.id for other in store.related(term.entity, predicate)):
                return word
    return _TYPE_WORD.get(term.entity.type, "someone")


def mask(text: str, store: Optional[OntologyStore] = None, *, purpose: str = "export") -> Masked:
    """Replace private names and values in *text*.

    purpose "lock_screen": only what a label says to mask, in plain words
    ("your child", "[address]"); blocked when a label says hide.
    purpose "cloud" / "export": every known name and labelled value becomes
    a numbered placeholder ("[person 1]", "[address 1]"); blocked (for
    cloud) when a label says never.
    """
    if store is None:
        from shield.ontology.store import get_store

        store = get_store()
    labels = defined(store)
    hits = scan(text, store)
    carried = set().union(*(t.labels for _, _, t in hits)) if hits else set()
    # A word like "allergic" or "bank" is private when it's about one of
    # your people ("Maya is allergic..."); on its own ("Add 'Dentist'") it isn't.
    if any(t.entity is not None and t.entity.type == "person" for _, _, t in hits):
        carried |= word_labels(text, store)
    if purpose == "lock_screen":
        strict = max((labels[n].lock_screen for n in carried if n in labels), key=_LOCK_ORDER.get, default="show")
        if strict == "hide":
            return Masked("Open SHIELD to see it.", carried, True)
    else:
        strict = max((labels[n].cloud for n in carried if n in labels), key=_CLOUD_ORDER.get, default="mask")
    out, mapping, numbers, last = [], {}, {}, 0
    seen: Dict[str, str] = {}
    for start, end, term in hits:
        out.append(text[last:start])
        original = text[start:end]
        if purpose == "lock_screen":
            needs = any(labels[n].lock_screen != "show" for n in term.labels if n in labels)
            out.append(_spoken(store, term) if needs else original)
        else:
            key = term.entity.name if term.entity is not None else term.text.lower()
            if key not in seen:
                kind = term.entity.type if term.entity is not None else (term.attribute or "private").replace("_", " ")
                if term.entity is not None and store.me() is not None and term.entity.id == store.me().id:
                    seen[key] = "[me]"
                else:
                    numbers[kind] = numbers.get(kind, 0) + 1
                    seen[key] = f"[{kind} {numbers[kind]}]"
                mapping[seen[key]] = term.entity.name if term.entity is not None else term.text
            out.append(seen[key])
        last = end
    out.append(text[last:])
    blocked = purpose == "cloud" and strict == "never"
    return Masked("".join(out), carried, blocked, mapping)


def for_lock_screen(*texts: str) -> List[str]:
    """Notification text, as it may appear on a locked phone or Mac. When
    any part must be hidden, every part is replaced. Never raises."""
    try:
        from shield.ontology.live import refresh

        refresh(notify=False)
        done = [mask(t or "", purpose="lock_screen") for t in texts]
    except Exception:  # noqa: BLE001 - a notification must still go out
        return list(texts)
    if any(m.blocked for m in done):
        return ["SHIELD" if i == 0 and len(texts) > 1 else "Open SHIELD to see it." for i in range(len(texts))]
    return [m.text for m in done]
