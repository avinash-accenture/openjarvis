# ruff: noqa: E501
"""Answer questions about your people and responsibilities from the
about-me store: plain lookups, no model, nothing changes."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Dict, List, Optional

from shield.ontology.store import Entity, Fact, OntologyStore, days_match

_QUESTION = re.compile(r"\?\s*$|^(?:what|when|where|who|whose|which|how|is|are|does|do|did|tell|show|remind me what)\b", re.I)
_TODAY = re.compile(
    r"\b(?:what(?:'s| is| am i| do i)?\s+(?:i\s+)?(?:handling|have to (?:do|take care of)|need to (?:do|take care of)|"
    r"on my plate|responsible for)|my (?:responsibilities|duties|to-?dos?)|things? (?:i'?m|i am) handling|"
    r"what needs taking care of|what do i need to take care of)\b",
    re.I,
)
# "What's my wife handling today?", "what does Jordan have to do today?"
_THEIR_DAY = re.compile(
    r"\b(?:handling|on (?:his|her|their) plate|responsible for|ha(?:s|ve) to (?:do|take care of)|"
    r"needs? to (?:do|take care of)|doing today|(?:his|her|their) (?:responsibilities|duties|to-?dos?))\b",
    re.I,
)
_BUS = re.compile(r"\bbus\b", re.I)
_AFTERNOON = re.compile(r"\b(?:afternoon|evening|home|drop[- ]?off|back|return)\b", re.I)
# You picking someone up (or meeting, collecting them) is the bus home;
# "when does the bus pick Maya up?" is still the morning one.
_YOU_COLLECT = re.compile(r"\b(?:i|we)\s+(?:\w+\s+){0,3}?(?:pick(?:ing)?|collect(?:ing)?|meet(?:ing)?|get(?:ting)?)\b|"
                         r"\bfrom (?:the )?bus\b", re.I)
_PICK_UP = re.compile(r"\b(?:pick(?:ing)?\s+(?:\w+\s+){0,3}?up|collect(?:ing)?)\b", re.I)
_SCHOOL_WHERE = re.compile(r"\b(?:where|which|what)\b.*\bschool\b|\bschool\b.*\b(?:called|name)\b|'s school\b", re.I)
_SCHOOL_WHEN = re.compile(r"\bschool\b.*\b(?:start|begin|end|finish|out|over|get out)\b|\b(?:start|end)s? school\b", re.I)
# "When does Maya's school reopen after the break?", "next school day?"
_REOPEN = re.compile(
    r"\b(?:re-?opens?|re-?opening|resumes?|back (?:to|in|at) school|go(?:es|ing)? back to school|return(?:s|ing)? to school|"
    r"school (?:starts? |begins? )?again|next school day|first day back|school back|classes (?:start|resume)|"
    r"(?:when|what day) (?:is|does) (?:the )?break end|break (?:end|over))\b",
    re.I,
)
_ROLE = re.compile(r"\bwhat does\b.*\bdo\b|\b(?:job|work|works|occupation|profession|role|grade)\b", re.I)
_BIRTHDAY = re.compile(r"\bbirthday\b|\bborn\b|\bhow old\b", re.I)
_ALLERGY = re.compile(r"\ballerg", re.I)
# "who's the decision maker?", "who is the primary contact for the school?"
_WHO_ROLE = re.compile(r"^who(?:'s| is)\s+(?:the|our|my)\s+(.+?)\s*\??$", re.I)
# Simple lookups: (question words, attribute, how to say it).
_LOOKUPS = [
    (r"\bteacher\b", "teacher", "teacher"),
    (r"\b(?:doctor|pediatrician|paediatrician|dentist)\b", "doctor", "doctor"),
    (r"\bemergency\b", "emergency_contact", "emergency contact"),
    (r"\b(?:allowed|can|may)\b.*\bpick\b.*\bup\b|\bpick-?up list\b|\bwho can collect\b", "pickup_allowed", "allowed pickups"),
    (r"\b(?:size|sizes)\b", "size", "sizes"),
    (r"\b(?:diet|vegetarian|vegan|eat meat|halal)\b", "diet", "diet"),
    (r"\b(?:phone|number)\b", "phone", "phone"),
]
_ADDRESS = re.compile(r"\baddress\b|^where(?:'s| is)\b", re.I)
_WHO = re.compile(r"^(?:who(?:'s| is)|tell me about|what do you know about)\b", re.I)
# "Any emails from Maya's school?" is a mail question, not about the school.
_MAIL = re.compile(r"\b(?:e-?mails?|mails?|messages?|inbox|texts?)\b", re.I)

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


_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_ORDINAL = r"(\d{1,2})(?:st|nd|rd|th)?"


def _when(question: str, today: date) -> Optional[date]:
    """The day a question is about ("tomorrow", "on Friday", "the 23rd",
    "Dec 23"), or None for "usually"."""
    q = question.lower()
    if re.search(r"\bday after tomorrow\b", q):
        return today + timedelta(days=2)
    if re.search(r"\btomorrow\b", q):
        return today + timedelta(days=1)
    if re.search(r"\b(?:today|tonight|this (?:morning|afternoon|evening))\b", q):
        return today
    month = re.search(r"\b(" + "|".join(_MONTHS) + r")[a-z]*\.?\s+" + _ORDINAL + r"\b", q) or \
        re.search(r"\b" + _ORDINAL + r"\s+(?:of\s+)?(" + "|".join(_MONTHS) + r")[a-z]*\b", q)
    if month:
        a, b = month.group(1), month.group(2)
        name, number = (a, b) if a.isalpha() else (b, a)
        try:
            found = date(today.year, _MONTHS.index(name[:3]) + 1, int(number))
        except ValueError:
            return None
        return found if found >= today - timedelta(days=7) else found.replace(year=today.year + 1)
    nth = re.search(r"\b(?:on\s+)?the\s+" + _ORDINAL + r"\b(?!\s*(?:minutes?|hours?|grade))", q)
    if nth:
        number = int(nth.group(1))
        for months_ahead in (0, 1, 2):
            year, month_no = today.year + (today.month - 1 + months_ahead) // 12, (today.month - 1 + months_ahead) % 12 + 1
            try:
                found = date(year, month_no, number)
            except ValueError:
                continue
            if found >= today:
                return found
        return None
    for i, name in enumerate(_WEEKDAYS):
        if re.search(rf"\b{name}\b", q):
            ahead = (i - today.weekday()) % 7
            if re.search(rf"\bnext\s+{name}\b", q) and ahead == 0:
                ahead = 7
            return today + timedelta(days=ahead)
    return None


def _week(question: str, today: date) -> Optional[List[date]]:
    """The days of "this week" (from today) or "next week" (Mon-Sun)."""
    q = question.lower()
    if re.search(r"\bnext week\b", q):
        start = today + timedelta(days=7 - today.weekday())
        return [start + timedelta(days=i) for i in range(7)]
    if re.search(r"\b(?:this|the rest of the) week\b", q):
        return [today + timedelta(days=i) for i in range(7 - today.weekday())]
    return None


def _school_day_answer(store: OntologyStore, who: Entity, attributes: List[str], today: date, asked: Optional[date],
                       label: Dict[str, str], thing: str, week: Optional[List[date]] = None) -> Optional[AboutAnswer]:
    """Bus and school-hours answers: for a given day (half days, holidays
    and the school calendar count), for each day of a week, or as usual
    plus what's coming up."""
    from shield.ontology import school_days as sd

    if week:
        lines = []
        for day in week:
            info = sd.day_info(store, who, day)
            when = day.strftime("%a %b ") + str(day.day)
            if info.no_school:
                if any(store.facts(who, a) or any(store.facts(s, a) for s in store.related(who, "attends")) for a in attributes):
                    if day.weekday() < 5:
                        lines.append(f"- {when}: no school ({info.label})")
                continue
            facts = [f for f in (sd.time_on(store, who, a, day, info) for a in attributes) if f is not None]
            if not facts:
                continue
            times = ", ".join(f"{spoken_time(f.at_time)}" + (f" at {f.place}" if f.place else "") for f in facts)
            special = f" ({info.label})" if info.special else ""
            lines.append(f"- {when}{special}: {times}")
        if not lines:
            return None
        heading = " and ".join(label.get(a, thing) for a in attributes)
        return AboutAnswer(f"{heading}:\n" + "\n".join(lines), "about.fact")

    schools = store.related(who, "attends")

    def facts_for(day: Optional[date]) -> List[Fact]:
        found = [f for a in attributes for f in store.facts(who, a, on=day)]
        own_special = {f.attribute for f in found if f.dated}
        for school in schools:
            found += [f for a in attributes if a not in own_special for f in store.facts(school, a, on=day)]
        return found

    def at(f: Fact) -> str:
        return (f"{spoken_time(f.at_time)}" if f.at_time else f.value) + (f", {f.place}" if f.place else "")

    if asked is not None:
        when = sd.spoken_day(asked, today)
        info = sd.day_info(store, who, asked)
        if info.no_school:
            return AboutAnswer(f"No school {when} ({info.label}), so no {thing}.", "about.fact")
        facts = [f for f in (sd.time_on(store, who, a, asked, info) for a in attributes) if f is not None]
        facts += [f for f in facts_for(asked) if not f.at_time and (f.dated or days_match(f.days, asked))]
        if not facts:
            if not facts_for(None):
                return None
            return AboutAnswer(f"No {thing} {when}.", "about.fact")
        lines = [f"{label.get(f.attribute, thing)} {when}: {at(f)}." for f in facts]
        if info.special:
            head = f"{when[0].upper() + when[1:]} is {info.label}"
            if info.early and not info.times_known:
                head += " (from the school calendar; I don't know the new times, so these are the usual ones)"
            lines.insert(0, head + ".")
        return AboutAnswer(" ".join(lines), "about.fact")

    facts = facts_for(None)
    if not facts:
        return None
    lines = [f"{label.get(f.attribute, thing)}: {_fact_line(f)}." for f in facts]
    notes = []
    for info in sd.upcoming(store, who, today, 7)[:3]:
        day = sd.spoken_day(info.day, today)
        if info.no_school:
            notes.append(f"no school {day} ({info.label})")
        elif info.early and info.times_known:
            changed = [f for f in (sd.time_on(store, who, a, info.day, info) for a in attributes) if f is not None and f.dated]
            notes.append(f"{day} is {info.label}: " + ", ".join(f"{label.get(f.attribute, thing)} {spoken_time(f.at_time)}" for f in changed)
                         if changed else f"{day} is {info.label}")
        elif info.early:
            notes.append(f"{day} is {info.label} on the school calendar (times not known)")
        else:
            notes.append(f"{day} is {info.label}")
    if notes:
        lines.append("Heads up: " + "; ".join(notes) + ".")
    return AboutAnswer(" ".join(lines), "about.fact")


def _reopen_answer(store: OntologyStore, who: Entity, q: str, today: date) -> AboutAnswer:
    from shield.ontology import school_days as sd

    if not store.related(who, "attends"):
        pupils = [e for e in store.entities("person") if store.related(e, "attends")]
        if len(pupils) == 1:
            who = pupils[0]
    name = "you" if who.is_me else who.name
    whose = "Your" if who.is_me else _possessive(who.name)
    r = sd.reopening(store, who, today)

    def fmt(d: date) -> str:
        spoken = sd.spoken_day(d, today)
        if d <= today + timedelta(days=1):
            return f"{spoken} ({d.strftime('%a %b')} {d.day})"
        return spoken + ("" if d.year == today.year else f" {d.year}")

    def times(d: date) -> str:
        bits = []
        start = sd.time_on(store, who, "school_start", d)
        if start is not None:
            bits.append(f"school starts at {spoken_time(start.at_time)}")
        bus = sd.time_on(store, who, "bus_pickup", d)
        if bus is not None:
            bits.append(f"the bus comes at {spoken_time(bus.at_time)}")
        return (" That day " + " and ".join(bits) + ".") if bits else ""

    source = {"about-me": "from about-me", "school calendar": "from the school calendar",
              "your calendar": "from your calendar"}.get(r.source, "")
    hint = (" Tip: name the school's calendar in about-me (calendar = \"...\" on the school) so Sam reads only that one."
            if r.source == "your calendar" else "")
    if r.in_break:
        if r.reopens is None:
            text = (f"{whose} school is off for {r.label} ({source}), and I can't see it reopening before "
                    f"{r.horizon.strftime('%B')} {r.horizon.day}. Add the break's end date in about-me if that's wrong.")
        else:
            text = f"{whose} school is off for {r.label} ({source}). It reopens {fmt(r.reopens)}.{times(r.reopens)}{hint}"
        return AboutAnswer(text, "about.fact")
    if r.next_school_day is None:
        return AboutAnswer(f"I can't find a school day for {name} in the next few months; check the school days in about-me.", "about.fact")
    nxt = r.next_school_day
    text = f"The next school day for {name} is {fmt(nxt)}.{times(nxt)}"
    if r.first_off is not None:
        reopen = f"school reopens {fmt(r.reopens)}" if r.reopens else "I can't see when it ends yet"
        text += f" The next break, {r.label} ({source}), starts {fmt(r.first_off)}; {reopen}."
    else:
        text += (f" No break on file before {r.horizon.strftime('%B')} {r.horizon.day} (I check about-me special days"
                 + (" and the school calendar)." if r.named_calendar else " and closure events like \"Winter break\" on your calendar)."))
    return AboutAnswer(text, "about.fact")


def _gap(question: str, who: Entity, attribute: str, text: str) -> AboutAnswer:
    """An "I don't have that yet" answer, noted for `shield about gaps`."""
    try:
        from shield.ontology.live import note_gap

        note_gap(question, "me" if who.is_me else who.name, attribute)
    except Exception:  # noqa: BLE001
        pass
    return AboutAnswer(text, "about.fact")


def _possessive(name: str) -> str:
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def _subject(store: OntologyStore, question: str) -> Optional[Entity]:
    mentioned = store.mentioned(question)
    # People first; then a school or organisation ("the school's phone").
    # A place is never the subject: "the bus home" isn't about "Home".
    people = [e for e in mentioned if e.type == "person"]
    others = [e for e in mentioned if e.type not in ("person", "place")]
    if people or others:
        return (people or others)[0]
    if re.search(r"\b(?:i|my|me)\b", question, re.I):
        return store.me()
    return None


def answer(question: str, today: date, store: Optional[OntologyStore] = None) -> Optional[AboutAnswer]:
    """An answer from the about-me store, or None if it isn't that kind of question."""
    q = (question or "").strip()
    if not q or not _QUESTION.search(q) or _MAIL.search(q):
        return None
    if store is None:
        from shield.ontology.live import refresh
        from shield.ontology.store import get_store

        refresh()  # picks up edits to about-me.toml (cheap when unchanged)
        store = get_store()
    if not store.entities():
        return None  # nothing filled in yet

    if _TODAY.search(q):
        return _today(store, today)
    if _THEIR_DAY.search(q):
        person = next((e for e in store.mentioned(q) if not e.is_me), None)
        if person is not None:
            return _today(store, today, person)

    if _ADDRESS.search(q):  # "what's the dance studio's address?", "where is Sunrise Dance Studio?"
        for entity in store.mentioned(q):
            facts = store.facts(entity, "address")
            if facts:
                return AboutAnswer(f"{entity.name}: {facts[0].value}.", "about.fact")

    by_role = _who_has_role(store, q)
    if by_role is not None:
        return by_role

    who = _subject(store, q)
    if who is None and (_BUS.search(q) or re.search(r"\bschool\b", q, re.I)):
        # "When's the bus?": the one person who goes to school, if just one.
        pupils = [e for e in store.entities("person") if store.related(e, "attends")]
        who = pupils[0] if len(pupils) == 1 else None
    if who is None:
        return None
    name = "you" if who.is_me else who.name
    whose = "Your" if who.is_me else _possessive(who.name)

    asked = _when(q, today)
    week = _week(q, today)
    if week and asked in (None, today):  # "today and the rest of this week"
        asked = None
    else:
        week = None if asked is not None else week

    if _BUS.search(q) or (_PICK_UP.search(q) and _YOU_COLLECT.search(q) and store.related(who, "attends")
                          and not any(e.type != "person" for e in store.mentioned(q))
                          and not re.search(r"\bfrom (?!(?:the )?(?:bus|school)\b)\w+", q, re.I)):
        attribute = "bus_dropoff" if (_AFTERNOON.search(q) or _YOU_COLLECT.search(q)) else "bus_pickup"
        wanted = [attribute] if (store.facts(who, attribute) or any(store.facts(s, attribute) for s in store.related(who, "attends"))) \
            else ["bus_pickup", "bus_dropoff"]
        label = {"bus_pickup": f"{whose} morning bus", "bus_dropoff": f"{whose} afternoon bus"}
        found = _school_day_answer(store, who, wanted, today, asked, label, "bus", week)
        return found or _gap(q, who, attribute, f"I don't have a bus time for {name} yet. Add it in about-me.toml.")

    if _REOPEN.search(q):
        return _reopen_answer(store, who, q, today)

    if _SCHOOL_WHEN.search(q) or (asked is not None and re.search(r"\bschool\b", q, re.I) and not _SCHOOL_WHERE.search(q)):
        wanted = ["school_end"] if re.search(r"\b(?:end|finish|out|over)\b", q, re.I) else (
            ["school_start"] if re.search(r"\b(?:start|begin)\b", q, re.I) else ["school_start", "school_end"])
        label = {"school_start": "School starts", "school_end": "School ends"}
        found = _school_day_answer(store, who, wanted, today, asked, label, "school", week)
        return found or _gap(q, who, wanted[0], f"I don't have school hours for {name} yet.")

    if _SCHOOL_WHERE.search(q):
        schools = store.related(who, "attends")
        if not schools:
            return _gap(q, who, "attends", f"I don't know which school {name} goes to yet.")
        return AboutAnswer(f"{name[0].upper() + name[1:]} {'go' if who.is_me else 'goes'} to {', '.join(s.name for s in schools)}.", "about.fact")

    if _BIRTHDAY.search(q):
        facts = store.facts(who, "birthday")
        if not facts:
            return None  # the calendar may know: let the birthday answer try
        return AboutAnswer(f"{whose} birthday: {facts[0].value}.", "about.fact")

    # "When did I last see the dentist?" is for the calendar, not this table.
    lookups = [] if re.search(r"\b(?:when|last|next|appointment|visit|saw|see)\b", q, re.I) else _LOOKUPS
    for pattern, attribute, label in lookups:
        if re.search(pattern, q, re.I):
            facts = store.facts(who, attribute)
            if not facts:
                return _gap(q, who, attribute, f"I don't have {whose.lower() if who.is_me else whose} {label} yet. Add it in about-me.toml.")
            return AboutAnswer(f"{whose} {label}: " + "; ".join(_fact_line(f) for f in facts) + ".", "about.fact")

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
            return _gap(q, who, "role", f"I don't know what {name} does yet.")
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


def _today(store: OntologyStore, today: date, person: Optional[Entity] = None) -> AboutAnswer:
    from shield.ontology.reminders import plan_day

    plans = plan_day(store, today, owner=person)
    whose, subject = ("your", "you're") if person is None else (_possessive(person.name), f"{person.name} is")
    if not plans:
        return AboutAnswer(f"Nothing from {whose} responsibilities is due today.", "about.today")
    lines, skipped = [], []
    for p in plans:
        r = p.responsibility
        if p.skipped:
            skipped.append(f"{r.title} ({p.skipped[0].lower() + p.skipped[1:]})")
            continue
        when = f"{spoken_time(p.at_time)}: " if p.at_time else ""
        for_whom = f" (for {r.for_whom})" if r.for_whom else ""
        for_whom += f" at {p.place}" if p.place else ""
        flag = " [important]" if r.importance in ("critical", "high") else ""
        note = f" [{p.note}]" if p.note else ""
        lines.append(f"- {when}{r.title}{for_whom}{flag}{note}")
    text = (f"Today {subject} handling:\n" + "\n".join(lines)) if lines else f"Nothing from {whose} responsibilities is due today."
    if skipped:
        text += "\nNot today: " + "; ".join(skipped) + "."
    return AboutAnswer(text, "about.today")
