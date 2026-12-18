# ruff: noqa: E501
"""Answer questions about your people and responsibilities from the
about-me store: plain lookups, no model, nothing changes."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import List, Optional

from shield.ontology.store import Entity, Fact, OntologyStore

_QUESTION = re.compile(r"\?\s*$|^(?:what|when|where|who|whose|which|how|is|are|does|do|did|tell|show|remind me what)\b", re.I)
_TODAY = re.compile(
    r"\b(?:what(?:'s| is| am i| do i)?\s+(?:i\s+)?(?:handling|have to (?:do|take care of)|need to (?:do|take care of)|"
    r"on my plate|responsible for)|my (?:responsibilities|duties|to-?dos?)|things? (?:i'?m|i am) handling|"
    r"what needs taking care of|what do i need to take care of)\b",
    re.I,
)
_BUS = re.compile(r"\bbus\b", re.I)
_AFTERNOON = re.compile(r"\b(?:afternoon|home|drop[- ]?off|back|return)\b", re.I)
_SCHOOL_WHERE = re.compile(r"\b(?:where|which|what)\b.*\bschool\b|\bschool\b.*\b(?:called|name)\b|'s school\b", re.I)
_SCHOOL_WHEN = re.compile(r"\bschool\b.*\b(?:start|begin|end|finish|out|over|get out)\b|\b(?:start|end)s? school\b", re.I)
_ROLE = re.compile(r"\bwhat does\b.*\bdo\b|\b(?:job|work|works|occupation|profession|role|grade)\b", re.I)
_BIRTHDAY = re.compile(r"\bbirthday\b|\bborn\b|\bhow old\b", re.I)
_ALLERGY = re.compile(r"\ballerg", re.I)
# "who's the decision maker?", "who is the primary contact for the school?"
_WHO_ROLE = re.compile(r"^who(?:'s| is)\s+(?:the|our|my)\s+(.+?)\s*\??$", re.I)
_WHO = re.compile(r"^(?:who(?:'s| is)|tell me about|what do you know about)\b", re.I)

_RELATION_WORDS = {
    "spouse_of": "spouse", "child_of": "child", "parent_of": "parent", "sibling_of": "sibling",
    "attends": "attends", "works_at": "works at", "lives_at": "lives at", "cares_for": "looks after", "sees": "sees",
}


@dataclass
class AboutAnswer:
    text: str
    intent: str  # about.fact | about.person | about.today


def spoken_time(hhmm: str) -> str:
    try:
        h, m = (int(x) for x in hhmm.split(":"))
    except ValueError:
        return hhmm
    suffix = "AM" if h < 12 else "PM"
    return f"{(h % 12) or 12}:{m:02d} {suffix}"


def spoken_days(days: str) -> str:
    text = (days or "").strip()
    low = text.lower()
    if not text:
        return ""
    if low in ("mon-fri", "weekdays"):
        return " on weekdays"
    if low in ("sat-sun", "weekends"):
        return " at weekends"
    return f" ({text})"


def _fact_line(f: Fact) -> str:
    parts = [f.value] if f.value else []
    if f.at_time:
        parts.append(f"at {spoken_time(f.at_time)}")
    line = " ".join(parts) + spoken_days(f.days)
    if f.place:
        line += f", {f.place}"
    return line.strip(" ,")


def _possessive(name: str) -> str:
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def _subject(store: OntologyStore, question: str) -> Optional[Entity]:
    people = [e for e in store.mentioned(question)]
    if people:
        return people[0]
    if re.search(r"\b(?:i|my|me)\b", question, re.I):
        return store.me()
    return None


def answer(question: str, today: date, store: Optional[OntologyStore] = None) -> Optional[AboutAnswer]:
    """An answer from the about-me store, or None if it isn't that kind of question."""
    q = (question or "").strip()
    if not q or not _QUESTION.search(q):
        return None
    if store is None:
        from shield.ontology.store import get_store

        store = get_store()
    if not store.entities():
        return None  # nothing filled in yet

    if _TODAY.search(q):
        return _today(store, today)

    by_role = _who_has_role(store, q)
    if by_role is not None:
        return by_role

    who = _subject(store, q)
    if who is None:
        return None
    name = "you" if who.is_me else who.name
    whose = "Your" if who.is_me else _possessive(who.name)

    if _BUS.search(q):
        attribute = "bus_dropoff" if _AFTERNOON.search(q) else "bus_pickup"
        facts = store.facts(who, attribute) or store.facts(who, "bus_pickup") + store.facts(who, "bus_dropoff")
        if not facts:
            return AboutAnswer(f"I don't have a bus time for {name} yet. Add it in about-me.toml.", "about.fact")
        label = {"bus_pickup": "morning bus", "bus_dropoff": "afternoon bus"}
        lines = [f"{whose} {label.get(f.attribute, 'bus')}: {_fact_line(f)}." for f in facts]
        return AboutAnswer(" ".join(lines), "about.fact")

    if _SCHOOL_WHEN.search(q):
        wanted = ["school_end"] if re.search(r"\b(?:end|finish|out|over)\b", q, re.I) else (
            ["school_start"] if re.search(r"\b(?:start|begin)\b", q, re.I) else ["school_start", "school_end"])
        facts = [f for a in wanted for f in store.facts(who, a)]
        for school in store.related(who, "attends"):
            facts += [f for a in wanted for f in store.facts(school, a)]
        if not facts:
            return AboutAnswer(f"I don't have school hours for {name} yet.", "about.fact")
        words = {"school_start": "starts", "school_end": "ends"}
        return AboutAnswer(" ".join(f"School {words[f.attribute]} {_fact_line(f)}." for f in facts), "about.fact")

    if _SCHOOL_WHERE.search(q):
        schools = store.related(who, "attends")
        if not schools:
            return AboutAnswer(f"I don't know which school {name} goes to yet.", "about.fact")
        return AboutAnswer(f"{name[0].upper() + name[1:]} {'go' if who.is_me else 'goes'} to {', '.join(s.name for s in schools)}.", "about.fact")

    if _BIRTHDAY.search(q):
        facts = store.facts(who, "birthday")
        if not facts:
            return None  # the calendar may know: let the birthday answer try
        return AboutAnswer(f"{whose} birthday: {facts[0].value}.", "about.fact")

    if _ALLERGY.search(q):
        facts = store.facts(who, "allergy")
        text = "; ".join(_fact_line(f) for f in facts) if facts else "none recorded"
        return AboutAnswer(f"{whose} allergies: {text}.", "about.fact")

    if re.search(r"\bwork\b.*\b(?:schedule|hours)\b|\bwhen does\b.*\bwork\b", q, re.I):
        facts = store.facts(who, "work_hours")
        if facts:
            return AboutAnswer(f"{whose} work hours: " + "; ".join(_fact_line(f) for f in facts) + ".", "about.fact")

    if _ROLE.search(q) and not _BUS.search(q):
        roles = [_fact_line(f) for f in store.facts(who, "role")]
        work = [e.name for e in store.related(who, "works_at")]
        if not roles and not work:
            return AboutAnswer(f"I don't know what {name} does yet.", "about.fact")
        text = f"{name[0].upper() + name[1:]}: " + "; ".join(roles + [f"works at {w}" for w in work]) + "."
        return AboutAnswer(text, "about.fact")

    if _WHO.search(q) and not who.is_me:
        return AboutAnswer(describe(store, who), "about.person")
    return None


def _who_has_role(store: OntologyStore, q: str) -> Optional[AboutAnswer]:
    """Answer "who's the decision maker?" from everyone's roles."""
    match = _WHO_ROLE.match(q.strip())
    if not match:
        return None
    wanted = re.sub(r"[^a-z0-9 ]+", " ", match.group(1).lower()).split()
    if not wanted:
        return None
    found: List[str] = []
    for entity in store.entities():
        for fact in store.facts(entity, "role"):
            words = re.sub(r"[^a-z0-9 ]+", " ", fact.value.lower()).split()
            if all(w in words for w in wanted):
                who = "You" if entity.is_me else entity.name
                found.append(f"{who} ({fact.value})")
    if not found:
        return None  # maybe it's a name: let the rest of answer() try
    if len(found) == 1:
        return AboutAnswer(found[0].replace(" (", ": ", 1).rstrip(")") + ".", "about.person")
    return AboutAnswer("; ".join(found) + ".", "about.person")


def describe(store: OntologyStore, who: Entity) -> str:
    profile = store.profile(who)
    me = store.me()
    parts: List[str] = []
    for predicate, other in profile.relations:
        word = _RELATION_WORDS.get(predicate, predicate.replace("_", " "))
        target = "you" if me is not None and other.id == me.id else other.name
        if predicate.endswith("_of"):
            parts.append(f"your {word}" if target == "you" else f"{word} of {target}")
        else:
            parts.append(f"{word} {target}")
    facts = [f"{f.attribute.replace('_', ' ')}: {_fact_line(f)}" for f in profile.facts]
    text = f"{who.name}" + (f" is {', '.join(parts)}" if parts else f" ({who.type})")
    if facts:
        text += ". " + "; ".join(facts)
    return text + "."


def _today(store: OntologyStore, today: date) -> AboutAnswer:
    items = store.responsibilities(today, owner=store.me())
    if not items:
        return AboutAnswer("Nothing from your responsibilities list is due today.", "about.today")
    lines = []
    for r in items:
        when = f"{spoken_time(r.at_time)}: " if r.at_time else ""
        for_whom = f" (for {r.for_whom})" if r.for_whom else ""
        flag = " [important]" if r.importance in ("critical", "high") else ""
        lines.append(f"- {when}{r.title}{for_whom}{flag}")
    return AboutAnswer("Today you're handling:\n" + "\n".join(lines), "about.today")
