# ruff: noqa: E501
"""What kind of school day is it? Normal, early, or no school.

Two sources, both on this Mac:

1. ``[[special_day]]`` entries in about-me.toml (they win: you wrote them).
2. The school's calendar in the Calendar app (name it on the school:
   ``calendar = "Lincoln Elementary"``). An all-day event there called
   "No school", "Winter break", "Holiday", "Closed"... means no school;
   "Half day", "Early dismissal"... means an early day.

Reminders for school things (the bus, pickup) are skipped on days with no
school, and Sam says so when asked about the bus.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

from shield.ontology.store import Entity, Fact, OntologyStore, days_match

logger = logging.getLogger(__name__)

NO_SCHOOL = re.compile(
    r"\b(?:no school|no classes|school (?:is )?closed|closed|holiday|break|recess|vacation|day off|"
    r"snow day|teacher (?:work|planning|in-?service)|in-?service|professional (?:development|learning)|"
    r"pd day|staff development|records day|non[- ]?student day|student holiday)\b",
    re.I,
)
EARLY = re.compile(
    r"\b(?:half[- ]day|early (?:release|dismissal|out)|minimum day|shortened day|noon dismissal|half-?day)\b", re.I
)
#: Attributes that don't happen on a day with no school.
SCHOOL_ATTRIBUTES = ("bus_pickup", "bus_dropoff", "school_start", "school_end")
#: Attributes an early dismissal moves.
EARLY_ATTRIBUTES = ("bus_dropoff", "school_end")


@dataclass
class DayInfo:
    day: date
    no_school: bool = False
    early: bool = False
    label: str = ""  # "Half day", "Winter break"
    source: str = ""  # "about-me" or "school calendar"
    times_known: bool = True  # early, with times from about-me (not just the calendar)

    @property
    def special(self) -> bool:
        return self.no_school or self.early or bool(self.label)


# The Calendar app is read at most every few minutes for the same days.
_CACHE: Dict[Tuple[date, date], Tuple[float, List[Any]]] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_SECONDS = 600.0


def _read_calendar(start: date, end: date) -> List[Any]:
    from shield.tools.personal_data import events_between

    return events_between(start, end)


def calendar_events(start: date, end: date, reader: Optional[Callable[[date, date], List[Any]]] = None) -> List[Any]:
    """Events from the Calendar app (on this Mac); [] if it can't be read."""
    key = (start, end)
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and time.time() - hit[0] < _CACHE_SECONDS and reader is None:
            return hit[1]
    try:
        events = list((reader or _read_calendar)(start, end))
    except Exception as exc:  # noqa: BLE001 - no calendar: just the about-me file
        logger.debug("School calendar unavailable: %s", exc)
        return []
    if reader is None:
        with _CACHE_LOCK:
            _CACHE[key] = (time.time(), events)
    return events


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def school_calendars(store: OntologyStore, who: Entity) -> List[str]:
    names = [f.value for school in store.related(who, "attends") for f in store.facts(school, "calendar") if f.value]
    names += [f.value for f in store.facts(who, "calendar") if f.value]
    return [n.strip().casefold() for n in names]


def _span(meta: Dict[str, Any]) -> Optional[Tuple[date, date]]:
    try:
        start = date.fromisoformat(str(meta.get("start", ""))[:10])
    except ValueError:
        return None
    try:
        end = date.fromisoformat(str(meta.get("end", ""))[:10])
    except ValueError:
        end = start
    if meta.get("all_day") and end > start:
        end -= timedelta(days=1)  # all-day events end at midnight after the last day
    return start, max(start, end)


def calendar_day(store: OntologyStore, who: Entity, day: date, events: Optional[List[Any]] = None) -> Optional[DayInfo]:
    """What the school's calendar says about *day*, or None."""
    names = school_calendars(store, who)
    if not names:
        return None
    if events is None:
        # Breaks start before the day asked about: look back a few weeks.
        events = calendar_events(day - timedelta(days=21), day)
    for doc in events:
        meta = getattr(doc, "metadata", None) or {}
        if str(meta.get("calendar", "")).strip().casefold() not in names:
            continue
        span = _span(meta)
        if span is None or not span[0] <= day <= span[1]:
            continue
        title = str(getattr(doc, "title", "") or "")
        if NO_SCHOOL.search(title) and not EARLY.search(title):
            return DayInfo(day, no_school=True, label=title, source="school calendar")
        if EARLY.search(title):
            return DayInfo(day, early=True, label=title, source="school calendar",
                           times_known=bool(early_shift(store, who)))
    return None


def early_shift(store: OntologyStore, who: Entity) -> str:
    """The school's "early_dismissal" shift, e.g. "-2h" ("" if not set)."""
    for owner in [who, *store.related(who, "attends")]:
        for f in store.facts(owner, "early_dismissal"):
            if f.value.strip():
                return f.value.strip()
    return ""


def time_on(store: OntologyStore, who: Entity, attribute: str, day: date,
            info: Optional[DayInfo] = None, events: Optional[List[Any]] = None) -> Optional[Fact]:
    """*who*'s *attribute* (with a time) on *day*: a special day's time from
    about-me, else the usual one, moved by the school's early_dismissal
    shift on an early day from its calendar. None if there's none that day."""
    from shield.ontology.importer import shift_time

    found: Optional[Fact] = None
    for owner in [who, *store.related(who, "attends")]:
        facts = [f for f in store.facts(owner, attribute, on=day) if f.at_time]
        dated = [f for f in facts if f.dated]
        if dated:
            return dated[0]  # about-me's special day wins
        usual = next((f for f in facts if days_match(f.days, day)), None)
        if usual is not None and found is None:
            found = usual
    if found is None:
        return None
    if attribute in EARLY_ATTRIBUTES:
        info = info or day_info(store, who, day, events)
        shift = early_shift(store, who)
        if info.early and info.source == "school calendar" and shift:
            try:
                moved = shift_time(found.at_time, shift)
            except Exception:  # noqa: BLE001 - a shift past midnight: keep the usual time
                moved = None
            if moved:
                return Fact(found.attribute, found.value, moved, "", found.place, day.isoformat(), day.isoformat())
    return found


def day_info(store: OntologyStore, who: Entity, day: date, events: Optional[List[Any]] = None) -> DayInfo:
    """Normal, early or no school for *who* on *day*. about-me wins over the calendar."""
    dated = [f for f in store.dated_facts(who, day, day) if f.covers(day)]
    if dated:
        label = next((f.value for f in dated if f.attribute == "special_day"), "") or "Special day"
        if any(f.attribute == "no_school" for f in dated):
            return DayInfo(day, no_school=True, label=label, source="about-me")
        early = any(f.attribute in SCHOOL_ATTRIBUTES for f in dated) or bool(EARLY.search(label))
        return DayInfo(day, early=early, label=label, source="about-me")
    from_calendar = calendar_day(store, who, day, events)
    return from_calendar or DayInfo(day)


def upcoming(store: OntologyStore, who: Entity, today: date, days: int = 7) -> List[DayInfo]:
    """Special days in the next *days* days (school days only)."""
    events = calendar_events(today - timedelta(days=21), today + timedelta(days=days)) if school_calendars(store, who) else []
    found = []
    for offset in range(days + 1):
        day = today + timedelta(days=offset)
        if day.weekday() >= 5:
            continue
        info = day_info(store, who, day, events)
        if info.special:
            found.append(info)
    return found


def spoken_day(day: date, today: date) -> str:
    if day == today:
        return "today"
    if day == today + timedelta(days=1):
        return "tomorrow"
    return day.strftime("%a %b ") + str(day.day)


# -- when does school reopen? ---------------------------------------------------------------

#: Without a named school calendar, an all-day event anywhere counts as a
#: school closure only if it reads like one ("Winter break", "No school").
_SCHOOLISH = re.compile(r"\b(?:school|schools|break|recess|no classes|students?|district)\b", re.I)
_NOT_CLOSURE = re.compile(r"\b(?:party|dinner|lunch|concert|show|game|practice|camp sign-?up|registration)\b", re.I)


def _any_calendar_day(store: OntologyStore, who: Entity, day: date, events: List[Any]) -> Optional[DayInfo]:
    names = [s.name.casefold() for s in store.related(who, "attends")] + [who.name.split()[0].casefold()]
    for doc in events:
        meta = getattr(doc, "metadata", None) or {}
        if not meta.get("all_day"):
            continue
        span = _span(meta)
        if span is None or not span[0] <= day <= span[1]:
            continue
        title = str(getattr(doc, "title", "") or "")
        if not NO_SCHOOL.search(title) or EARLY.search(title) or _NOT_CLOSURE.search(title):
            continue
        if _SCHOOLISH.search(title) or any(n and n in title.casefold() for n in names):
            return DayInfo(day, no_school=True, label=title, source="your calendar")
    return None


def school_weekday(store: OntologyStore, who: Entity, day: date) -> bool:
    """A usual school day of the week (from school_start days, else Mon-Fri)."""
    facts = [f for owner in [who, *store.related(who, "attends")] for f in store.facts(owner, "school_start") if f.days and not f.dated]
    if facts:
        return any(days_match(f.days, day) for f in facts)
    return day.weekday() < 5


@dataclass
class Reopening:
    in_break: bool
    label: str = ""  # the break's name
    source: str = ""  # about-me, school calendar, your calendar
    first_off: Optional[date] = None  # first school day of the break
    reopens: Optional[date] = None  # first school day after it (None: not within the horizon)
    next_school_day: Optional[date] = None
    horizon: Optional[date] = None
    named_calendar: bool = False


def reopening(store: OntologyStore, who: Entity, today: date, horizon_days: int = 120,
              events: Optional[List[Any]] = None) -> Reopening:
    """Is *who* on a break now (or next), and the first school day after it.

    Not on a break: the next break within the horizon, if any, and when
    school reopens after that one. Sources: about-me special days, the named
    school calendar, else all-day closure-looking events on any calendar."""
    named = bool(school_calendars(store, who))
    end = today + timedelta(days=horizon_days)
    if events is None:
        events = calendar_events(today - timedelta(days=21), end)

    def info(day: date) -> DayInfo:
        found = day_info(store, who, day, events)
        if not found.special and not named:
            found = _any_calendar_day(store, who, day, events) or found
        return found

    school_days = [d for d in (today + timedelta(days=i) for i in range(horizon_days + 1)) if school_weekday(store, who, d)]
    result = Reopening(in_break=False, horizon=end, named_calendar=named)
    off: Optional[DayInfo] = None
    for day in school_days:
        day_is = info(day)
        if day_is.no_school:
            if off is None:
                off = day_is
                if result.next_school_day is None:
                    result.in_break = True
            continue
        if result.next_school_day is None:
            result.next_school_day = day
        if off is not None:
            result.reopens = day
            break
    if off is not None:
        result.label, result.source, result.first_off = off.label, off.source, off.day
    return result
