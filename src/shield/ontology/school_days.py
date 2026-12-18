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

from shield.ontology.store import Entity, OntologyStore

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
            return DayInfo(day, early=True, label=title, source="school calendar", times_known=False)
    return None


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
