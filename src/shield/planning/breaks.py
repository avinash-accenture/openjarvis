# ruff: noqa: E501
"""School breaks of three days or more, from the school calendar.

A break is a run of days off for every school child in about-me: weekends
plus no-school days (the school's calendar in the Calendar app, and your
[[special_day]] entries), so a Monday holiday makes a 3-day weekend and a
spring break with both weekends is 9 or 10 days. Summer is the time between
the school's "Last day of school" and the next "First day of school".
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple

from shield.ontology import school_days

LAST_DAY = re.compile(r"\b(?:last day (?:of|for) (?:school|students|classes)|last day of the school year|school ends|final day of school)\b", re.I)
FIRST_DAY = re.compile(r"\b(?:first day (?:of|for) (?:school|students|classes)|first day of the school year|school (?:begins|starts|opens))\b", re.I)
MIN_DAYS = 3


@dataclass
class Break:
    start: date
    end: date
    name: str
    kind: str  # thanksgiving, winter, february, spring, summer, long weekend, break; trip:<place> for your own dates
    estimated: bool = False  # the end isn't on the calendar yet (summer before next year's calendar is out)
    preferred: Optional[Tuple[date, date]] = None  # a trip's own dates (start/end add the flex days)

    @property
    def is_trip(self) -> bool:
        return self.kind.startswith("trip:")

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.start.isoformat()}"

    def text(self) -> str:
        end = f"{_d(self.end)}, estimated" if self.estimated else _d(self.end)
        return f"{self.name}: {_d(self.start)} to {end} ({self.days} days)"


def _d(day: date) -> str:
    return f"{day.strftime('%a %b')} {day.day}"


_CLOSED = re.compile(r"\s*[-–:(]\s*(?:all\s+)?(?:schools?\s+)?(?:are\s+)?(?:closed|no school|no classes)\b.*$", re.I)


def short_name(title: str) -> str:
    """'Spring Break - Schools Closed for Teachers & Students' -> 'Spring Break'."""
    name = _CLOSED.sub("", title or "").strip(" -–:")
    return name or (title or "").strip()


def labor_day(year: int) -> date:
    day = date(year, 9, 1)
    return day + timedelta(days=(0 - day.weekday()) % 7)


def kind_of(name: str, start: date, days: int) -> str:
    text = name.casefold()
    if "thanksgiving" in text:
        return "thanksgiving"
    if "summer" in text:
        return "summer"
    if re.search(r"spring|easter", text):
        return "spring"
    if re.search(r"christmas|winter|holiday|new year", text) and start.month in (12, 1):
        return "winter"
    if start.month == 2 and (re.search(r"mid-?winter|february|presidents", text) or days >= 5):
        return "february"
    if start.month == 11 and start.day >= 20 and days >= 4:
        return "thanksgiving"
    if start.month == 12 and start.day >= 18:
        return "winter"
    return "long weekend" if days <= 4 else "break"


def school_children(store: Any) -> List[Any]:
    """People who attend a school whose calendar is named in about-me."""
    return [p for p in store.entities("person") if school_days.school_calendars(store, p)]


def _summer(store: Any, who: Any, events: List[Any], estimated: Optional[Set[date]] = None) -> Dict[date, str]:
    names = set(school_days.school_calendars(store, who))
    lasts, firsts = [], []
    for doc in events:
        meta = getattr(doc, "metadata", None) or {}
        if str(meta.get("calendar", "")).strip().casefold() not in names:
            continue
        try:
            day = date.fromisoformat(str(meta.get("start", ""))[:10])
        except ValueError:
            continue
        title = str(getattr(doc, "title", "") or "")
        if LAST_DAY.search(title):
            lasts.append(day)
        elif FIRST_DAY.search(title):
            firsts.append(day)
    off: Dict[date, str] = {}
    for last in sorted(set(lasts)):
        nxt = min((f for f in firsts if f > last), default=None)
        guessed = nxt is None and last.month in (5, 6, 7)
        if guessed:  # next year's calendar isn't out yet: school usually starts after Labor Day
            nxt = labor_day(last.year) + timedelta(days=1)
            if estimated is not None:
                estimated.add(nxt - timedelta(days=1))
        if nxt is None or (nxt - last).days > 120:
            continue
        day = last + timedelta(days=1)
        while day < nxt:
            off[day] = "Summer break"
            day += timedelta(days=1)
    return off


def trips(wishlist: Optional[List[Any]], today: date) -> List[Break]:
    """Wishlist places with their own dates (e.g. a family trip to Las Vegas), as breaks of their own."""
    if wishlist is None:
        try:
            from shield.planning import prefs

            wishlist = prefs.wishes()
        except Exception:  # noqa: BLE001 - no about-me yet
            wishlist = []
    out = []
    for w in wishlist:
        if getattr(w, "dated", False) and w.ret >= today:
            flex = timedelta(days=w.flex)
            out.append(Break(max(w.depart - flex, today), w.ret + flex, f"{w.place} trip", w.trip_kind,
                             preferred=(w.depart, w.ret)))
    return out


def find(store: Any, today: Optional[date] = None, horizon: int = 400, events: Optional[List[Any]] = None,
         children: Optional[List[Any]] = None, wishlist: Optional[List[Any]] = None) -> List[Break]:
    """Breaks of 3+ days that haven't ended, and trips with their own dates, soonest first."""
    today = today or date.today()
    own = trips(wishlist, today)
    school = school_breaks(store, today, horizon, events, children)
    return sorted(school + own, key=lambda b: (b.start, b.is_trip))


def school_breaks(store: Any, today: date, horizon: int = 400, events: Optional[List[Any]] = None,
                  children: Optional[List[Any]] = None) -> List[Break]:
    """School breaks of 3+ days that haven't ended, soonest first."""
    children = school_children(store) if children is None else children
    if not children:
        return []
    if events is None:
        events = school_days.calendar_events(today - timedelta(days=21), today + timedelta(days=horizon))
    labels: Dict[date, Counter] = {}
    off_all: Optional[Set[date]] = None
    guessed_ends: Set[date] = set()
    for who in children:
        summer = _summer(store, who, events, guessed_ends)
        off: Set[date] = set()
        for offset in range(-14, horizon + 1):
            day = today + timedelta(days=offset)
            if day in summer:
                off.add(day)
                labels.setdefault(day, Counter())[summer[day]] += 1
                continue
            info = school_days.day_info(store, who, day, events)
            if info.no_school:
                off.add(day)
                if info.label:
                    labels.setdefault(day, Counter())[short_name(info.label)] += 1
            elif day.weekday() >= 5:
                off.add(day)
        off_all = off if off_all is None else off_all & off
    found: List[Break] = []
    days = sorted(off_all or ())
    run: List[date] = []
    for day in days + [None]:  # type: ignore[list-item]
        if day is not None and run and day == run[-1] + timedelta(days=1):
            run.append(day)
            continue
        if run and len(run) >= MIN_DAYS and run[-1] >= today and any(d.weekday() < 5 for d in run):
            counts = Counter()
            for d in run:
                counts.update(labels.get(d, Counter()))
            name = counts.most_common(1)[0][0] if counts else "Long weekend"
            found.append(Break(run[0], run[-1], name, kind_of(name, run[0], len(run)), estimated=run[-1] in guessed_ends))
        run = [day] if day is not None else []
    return found
