# ruff: noqa: E501
"""Life areas: everything for one part of life in one place.

"What's going on with school this week?" gathers, for that area (from the
vocabulary's [areas]):

- special days (half days, no school) from about-me and the school calendar,
- responsibilities in that area that come up,
- calendar events linked to it (see links.py),
- recent mail from the people and places in it (their email facts).

All read on this Mac; nothing is sent anywhere.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from shield.ontology.store import Entity, OntologyStore, Responsibility

MAIL_DAYS = 7
_GENERIC = {"events", "event", "things", "stuff", "your", "home"}


@dataclass
class AreaView:
    area: str
    start: date
    end: date
    days: List[Tuple[str, Any]] = field(default_factory=list)  # (person, school_days.DayInfo)
    duties: List[Tuple[Responsibility, List[date]]] = field(default_factory=list)
    events: List[Any] = field(default_factory=list)
    mail: List[Tuple[str, Any]] = field(default_factory=list)  # (who, MailRef)
    problems: List[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.days or self.duties or self.events or self.mail)

    def to_dict(self, store: Optional[OntologyStore] = None) -> Dict[str, Any]:
        """For the app's Areas page."""
        def day_text(info: Any) -> str:
            if info.no_school:
                return f"No school ({info.label})" if info.label else "No school"
            return info.label or "Early dismissal"

        events = []
        for doc in self.events:
            meta = doc.metadata or {}
            about = meta.get("about") or {}
            events.append({"title": doc.title or "", "start": str(meta.get("start", "")), "all_day": bool(meta.get("all_day")),
                           "location": meta.get("location", "") or "", "responsibility": about.get("responsibility", ""),
                           "people": about.get("people") or []})
        return {
            "area": self.area,
            "description": (store.vocab.areas.get(self.area, "") if store is not None else ""),
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "special_days": [{"day": info.day.isoformat(), "who": who, "text": day_text(info)} for who, info in self.days],
            "responsibilities": [{"title": r.title, "time": r.at_time, "place": r.place, "cadence": r.cadence,
                                  "days": [d.isoformat() for d in days]} for r, days in self.duties],
            "events": events,
            "mail": [{"who": who, "subject": ref.subject, "sender": getattr(ref, "sender_name", "") or ref.sender,
                      "received": ref.received.isoformat(), "unread": bool(getattr(ref, "unread", False)),
                      "message_id": ref.message_id} for who, ref in self.mail],
            "problems": list(self.problems),
        }

    def text(self, today: date) -> str:
        from shield.ontology.answers import spoken_time
        from shield.ontology.school_days import spoken_day

        span = _span_words(self.start, self.end, today)
        if self.empty:
            out = f"Nothing for {self.area} {span}: no special days, responsibilities, linked events or mail from the last {MAIL_DAYS} days."
            return out + "".join(f"\n({p})" for p in self.problems)
        lines = [f"{self.area.title()}, {span}:"]
        if self.days:
            lines.append("Special days:")
            for who, info in self.days:
                what = f"no school ({info.label})" if info.no_school and info.label else "no school" if info.no_school else info.label or "early dismissal"
                lines.append(f"- {_cap(spoken_day(info.day, today))}: {who}: {what}")
        if self.duties:
            lines.append("Responsibilities:")
            for r, days in self.duties:
                when = spoken_time(r.at_time) if r.at_time else ""
                where = f" at {r.place}" if r.place else ""
                if len(days) > 2:
                    lines.append(f"- {r.title}{where}: {len(days)} days" + (f", {when}" if when else ""))
                else:
                    for day in days:
                        lines.append(f"- {_cap(spoken_day(day, today))}" + (f" {when}" if when else "") + f": {r.title}{where}")
        if self.events:
            lines.append("Calendar:")
            for doc in self.events:
                meta = doc.metadata or {}
                lines.append(f"- {_event_when(meta, today)}: {doc.title}" + (f" @ {meta['location']}" if meta.get("location") else ""))
        if self.mail:
            lines.append(f"Mail (last {MAIL_DAYS} days):")
            for who, ref in self.mail:
                got = ref.received.date()
                day = "Yesterday" if got == today - timedelta(days=1) else _cap(spoken_day(got, today))
                lines.append(f"- {day}: \"{ref.subject}\" from {who} [{ref.message_id}]")
        lines.extend(f"({p})" for p in self.problems)
        return "\n".join(lines)


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _span_words(start: date, end: date, today: date) -> str:
    from shield.ontology.school_days import spoken_day

    if start == end:
        return spoken_day(start, today)
    return f"{spoken_day(start, today)} to {spoken_day(end, today)}"


def _event_when(meta: Dict[str, Any], today: date) -> str:
    from datetime import datetime

    from shield.ontology.school_days import spoken_day

    raw = str(meta.get("start", ""))
    try:
        when = datetime.fromisoformat(raw[:19])
    except ValueError:
        return raw[:10]
    day = _cap(spoken_day(when.date(), today))
    if meta.get("all_day") or len(raw) <= 10:
        return day
    return f"{day} {when.strftime('%I:%M %p').lstrip('0')}"


def _stems(text: str) -> set:
    from shield.ontology.links import _stem

    return {_stem(w) for w in re.findall(r"[a-z]+", (text or "").lower()) if len(w) >= 4 and w not in _GENERIC}


def find_area(text: str, store: OntologyStore) -> Optional[str]:
    """The area *text* names: its key ("school") or a word from its
    description ("dance" -> activities, "doctor" -> health)."""
    asked = _stems(text)
    lowered = (text or "").lower()
    for key in store.vocab.areas:
        if re.search(rf"\b{re.escape(key)}\b", lowered):
            return key
    for key, description in store.vocab.areas.items():
        if asked & _stems(description):
            return key
    return None


def overview(area: str, start: date, end: date, store: Optional[OntologyStore] = None,
             today: Optional[date] = None, events: Optional[List[Any]] = None) -> AreaView:
    from shield.ontology import links

    store = links._store(store)
    today = today or start
    view = AreaView(area, start, end)
    in_area = [e for e in store.entities() if links._area_of(store, e) == area]

    if area == "school":
        from shield.ontology import school_days

        for person in store.entities("person"):
            if not store.related(person, "attends"):
                continue
            try:
                found = school_days.upcoming(store, person, start, max(0, (end - start).days))
            except Exception:  # noqa: BLE001 - the Calendar app may be unavailable
                found = []
            view.days.extend((person.name.split()[0], info) for info in found if info.day <= end)

    by_id: Dict[int, Tuple[Responsibility, List[date]]] = {}
    day = start
    while day <= end:
        for r in store.responsibilities(day):
            if r.area == area:
                by_id.setdefault(r.id, (r, []))[1].append(day)
        day += timedelta(days=1)
    view.duties = list(by_id.values())

    try:
        from shield.tools.personal_data import events_between

        seen = set()
        for doc in (events if events is not None else events_between(start, end)):
            meta = doc.metadata or {}
            key = (str(meta.get("start", ""))[:10], (doc.title or "").casefold().replace("\u2019", "'"))
            if (meta.get("about") or {}).get("area") == area and key not in seen:
                seen.add(key)
                view.events.append(doc)
    except Exception:  # noqa: BLE001
        view.problems.append("the calendar couldn't be read here")

    try:
        refs: Dict[int, Tuple[str, Any]] = {}
        for entity in in_area:
            if not links.addresses(store, entity):
                continue
            found = links.search_linked(entity.name, days_back=MAIL_DAYS, limit=5, store=store)
            for ref in (found[1] if found else []):
                refs.setdefault(ref.row_id, (entity.name, ref))
        view.mail = sorted(refs.values(), key=lambda pair: pair[1].received, reverse=True)[:8]
    except Exception:  # noqa: BLE001
        view.problems.append("mail couldn't be read here")
    return view


# -- "what's going on with school this week?" ------------------------------------------

_ASK = re.compile(
    r"^(?:(?:hey|ok)\s+)?(?:sam(?:antha)?[,:]?\s+)?"
    r"(?:what(?:'s| is)|anything|is there anything|any news|what do (?:i|we) have)\s+"
    r"(?:(?:new|going on|happening|coming up|up|planned|on)\s+)?(?:with|for|in|at|about)\s+(?:the\s+|my\s+|our\s+)?(?P<what>[a-z' -]+?)"
    r"(?P<when>\s+(?:today|tomorrow|this week(?:end)?|next week|over the (?:next|coming) (?:few days|week)))?\s*\??$",
    re.I,
)
_STUFF = re.compile(r"^(?P<what>[a-z' -]+?)\s+(?:stuff|updates|summary|overview|round-?up)(?P<when>\s+(?:today|tomorrow|this week|next week))?\s*\??$", re.I)


def parse(question: str, today: date, store: OntologyStore) -> Optional[Tuple[str, date, date]]:
    """(area, start, end) when *question* asks about a life area."""
    q = (question or "").strip()
    m = _ASK.match(q) or _STUFF.match(q)
    if not m:
        return None
    area = find_area(m.group("what"), store)
    if area is None:
        return None
    when = (m.group("when") or "").strip().lower()
    if when == "today":
        return area, today, today
    if when == "tomorrow":
        return area, today + timedelta(days=1), today + timedelta(days=1)
    if when == "next week":
        monday = today + timedelta(days=7 - today.weekday())
        return area, monday, monday + timedelta(days=6)
    if when == "this weekend":
        saturday = today + timedelta(days=max(0, 5 - today.weekday()))
        return area, saturday, saturday + timedelta(days=1 if saturday.weekday() == 5 else 0)
    if when == "this week":
        return area, today, today + timedelta(days=6 - today.weekday())
    return area, today, today + timedelta(days=6)


def answer(question: str, today: date, store: Optional[OntologyStore] = None) -> Optional[str]:
    from shield.ontology import links

    store = links._store(store)
    if not store.entities():
        return None
    found = parse(question, today, store)
    if found is None:
        return None
    area, start, end = found
    return overview(area, start, end, store, today).text(today)


# The order areas are spoken in the morning briefing; others follow.
BRIEFING_ORDER = ("school", "activities", "family", "health", "home", "finance", "travel", "work")


def briefing_items(start: date, end: date, store: Optional[OntologyStore] = None) -> List[Dict[str, str]]:
    """For the morning briefing: special days and the responsibilities that
    aren't everyday routine (once, weekly...), as {area, day, title, time,
    kind}. Everyday ones (the bus) are already reminders."""
    from shield.ontology import links

    store = links._store(store)
    if not store.entities():
        return []
    items: List[Dict[str, str]] = []
    for person in store.entities("person"):
        if not store.related(person, "attends"):
            continue
        try:
            from shield.ontology import school_days

            found = school_days.upcoming(store, person, start, max(0, (end - start).days))
        except Exception:  # noqa: BLE001
            found = []
        for info in found:
            if info.day > end:
                continue
            what = f"no school ({info.label})" if info.no_school and info.label else "no school" if info.no_school else info.label or "early dismissal"
            items.append({"area": "school", "day": info.day.isoformat(), "title": f"{person.name.split()[0]}: {what}",
                          "time": "", "kind": "special_day"})
    day = start
    while day <= end:
        for r in store.responsibilities(day):
            if not r.area or r.cadence in ("daily", "weekdays"):
                continue
            items.append({"area": r.area, "day": day.isoformat(), "title": r.title, "time": r.at_time,
                          "kind": "responsibility", "place": r.place})
        day += timedelta(days=1)
    return items


def all_areas(start: date, end: date, store: Optional[OntologyStore] = None) -> List[Dict[str, Any]]:
    """Every area, for the Areas page: the calendar is read once. Areas with
    something in them come first, in briefing order."""
    from shield.ontology import links

    store = links._store(store)
    events: Optional[List[Any]]
    try:
        from shield.tools.personal_data import events_between

        events = events_between(start, end)
    except Exception:  # noqa: BLE001
        events = None
    members = dict(areas_of(store))
    out = []
    for key in store.vocab.areas:
        view = overview(key, start, end, store, start, events=events)
        item = view.to_dict(store)
        item["members"] = [e.name for e in members.get(key, [])]
        item["empty"] = view.empty
        out.append(item)
    rank = {k: i for i, k in enumerate(BRIEFING_ORDER)}
    out.sort(key=lambda a: (a["empty"], rank.get(a["area"], len(rank))))
    return out


def areas_of(store: OntologyStore) -> List[Tuple[str, List[Entity]]]:
    """Each area with the people and places in it (for shield about area)."""
    from shield.ontology import links

    out = []
    for key in store.vocab.areas:
        members = [e for e in store.entities() if links._area_of(store, e) == key]
        out.append((key, members))
    return out
