# ruff: noqa: E501
"""Understand "add dentist on Friday at 3pm (to my calendar)" without the model.

Only sentences with a clear day and time (or "all day") are read; anything
else returns None and goes to the assistant. The result is a proposal: it
waits for your approval like every other calendar change.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional

from shield.agents.reminder_parse import _AT, _WEEKDAYS, _clock

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

_COMMAND = re.compile(
    r"^(?:(?:hey|hi|ok|okay)\s+\w+[,\s]+)?(?:please\s+|can you\s+|could you\s+|would you\s+)?"
    r"(?P<verb>add|put|schedule|book|create|set up|make)\s+"
    r"(?:an?\s+(?:event|appointment|meeting)\s+(?:for\s+)?|(?:an?\s+)?(?:calendar\s+)?event\s+(?:for\s+)?)?"
    r"(?P<rest>.+?)[.!]*$",
    re.IGNORECASE,
)
_CALENDAR = re.compile(
    r"\s*\b(?:to|on|in|into)\s+(?:my|the|our)\s+(?:(?P<name>[\w'’ -]{1,30}?)\s+)?calendar\b",
    re.IGNORECASE,
)
_DATE = re.compile(
    r"\b(?:on\s+)?(?:(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+(?P<d1>\d{1,2})(?:st|nd|rd|th)?"
    r"|(?P<d2>\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<mon2>jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"
    r"|(?P<m3>\d{1,2})/(?P<d3>\d{1,2})(?:/(?P<y3>\d{2,4}))?"
    r"|the\s+(?P<d4>\d{1,2})(?:st|nd|rd|th))\b",
    re.IGNORECASE,
)
_DAY_WORD = re.compile(r"\b(?:on\s+)?(today|tonight|tomorrow|day after tomorrow)\b", re.IGNORECASE)
_WEEKDAY = re.compile(r"\b(?:on\s+|next\s+|this\s+|coming\s+)?(" + "|".join(_WEEKDAYS) + r")\b", re.IGNORECASE)
_RANGE = re.compile(
    r"\bfrom\s+(?P<h1>\d{1,2})(?::(?P<m1>\d{2}))?\s*(?P<ap1>am|pm|a\.m\.|p\.m\.)?\s*(?:to|until|till|-)\s*"
    r"(?P<h2>\d{1,2})(?::(?P<m2>\d{2}))?\s*(?P<ap2>am|pm|a\.m\.|p\.m\.)?",
    re.IGNORECASE,
)
_FOR = re.compile(
    r"\bfor\s+(?P<n>\d+(?:\.\d+)?|an?|half an?|one|two|three)\s*(?P<unit>minutes?|mins?|hours?|hrs?)\b",
    re.IGNORECASE,
)
_ALL_DAY = re.compile(r"\b(?:all[- ]day|the whole day)\b", re.IGNORECASE)
_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3}


@dataclass
class ParsedEvent:
    title: str
    start: datetime
    end: Optional[datetime]
    all_day: bool
    location: str
    calendar: str


def _meridiem(hour: int, minute: int, ap: str, default_pm: bool) -> Optional[time]:
    ap = (ap or "").lower().replace(".", "")
    if hour > 23 or minute > 59:
        return None
    if ap == "pm" and hour < 12:
        hour += 12
    elif ap == "am" and hour == 12:
        hour = 0
    elif not ap and default_pm and 1 <= hour <= 7:
        hour += 12
    return time(hour, minute)


def _day(text: str, today: date, used: list) -> Optional[date]:
    m = _DATE.search(text)
    if m:
        used.append(m.span())
        if m.group("m3"):
            month, day = int(m.group("m3")), int(m.group("d3"))
            year = int(m.group("y3")) if m.group("y3") else today.year
            year += 2000 if year < 100 else 0
        elif m.group("d4"):
            month, day, year = today.month, int(m.group("d4")), today.year
            try:
                if date(year, month, day) < today:
                    month, year = (1, year + 1) if month == 12 else (month + 1, year)
            except ValueError:
                return None
        else:
            mon = (m.group("mon") or m.group("mon2")).lower()[:3]
            month, day, year = _MONTHS[mon], int(m.group("d1") or m.group("d2")), today.year
        try:
            found = date(year, month, day)
        except ValueError:
            return None
        if found < today and not m.group("y3"):
            try:
                found = date(year + 1, month, day)
            except ValueError:
                return None
        return found
    m = _DAY_WORD.search(text)
    if m:
        used.append(m.span())
        return today + timedelta(days={"today": 0, "tonight": 0, "tomorrow": 1}.get(m.group(1).lower(), 2))
    m = _WEEKDAY.search(text)
    if m:
        used.append(m.span())
        target = _WEEKDAYS.index(m.group(1).lower())
        ahead = (target - today.weekday()) % 7
        if ahead == 0 or "next" in m.group(0).lower():
            ahead = ahead or 7
        return today + timedelta(days=ahead)
    return None


def parse(question: str, now: datetime) -> Optional[ParsedEvent]:
    match = _COMMAND.match(question.strip())
    if not match:
        return None
    rest = match.group("rest").strip()
    calendar = ""
    cal = _CALENDAR.search(rest)
    said_calendar = bool(cal) or match.group("verb").lower() in ("schedule", "book")
    if cal:
        name = (cal.group("name") or "").strip()
        calendar = "" if name.lower() in ("", "my", "the", "our") else name.title()
        rest = (rest[: cal.start()] + " " + rest[cal.end():]).strip()
    if re.search(r"\b(?:list|reminders?|notes?)\b", rest, re.I) and not said_calendar:
        return None  # lists, reminders and notes have their own answers
    used: list = []
    day = _day(rest, now.date(), used)
    all_day = bool(_ALL_DAY.search(rest))
    if all_day:
        used.append(_ALL_DAY.search(rest).span())
    start_t = end_t = None
    rng = _RANGE.search(rest)
    if rng:
        ap2 = rng.group("ap2") or ""
        start_t = _meridiem(int(rng.group("h1")), int(rng.group("m1") or 0), rng.group("ap1") or ap2, True)
        end_t = _meridiem(int(rng.group("h2")), int(rng.group("m2") or 0), ap2 or rng.group("ap1") or "", True)
        used.append(rng.span())
    else:
        clock = None
        for m in _AT.finditer(rest):
            if any(s <= m.start() < e for s, e in used):
                continue
            clock = m
            break
        if clock:
            start_t = _clock(clock)
            if start_t is None:
                return None
            used.append(clock.span())
    duration = None
    dur = _FOR.search(rest)
    if dur:
        amount = dur.group("n").lower()
        n = 0.5 if amount.startswith("half") else _WORDS.get(amount) or float(amount)
        duration = timedelta(minutes=n) if dur.group("unit").lower().startswith("m") else timedelta(hours=n)
        used.append(dur.span())
    if day is None and start_t is not None and said_calendar:
        day = now.date() if datetime.combine(now.date(), start_t, tzinfo=now.tzinfo) > now else now.date() + timedelta(days=1)
    if day is None or (start_t is None and not all_day):
        return None  # not sure enough: let the assistant ask
    title = rest
    for s, e in sorted(used, reverse=True):
        title = title[:s] + " " + title[e:]
    title = re.sub(r"\s+", " ", title).strip(" ,.;:-")
    location = ""
    loc = re.search(r"\s+(?:at|in)\s+(?P<place>[A-Z0-9][\w'’&., -]*)$", title)
    if loc and not re.fullmatch(r"(?:the\s+)?(?:morning|afternoon|evening|night)", loc.group("place"), re.I):
        location = loc.group("place").strip(" ,.")
        title = title[: loc.start()]
    title = re.sub(r"\b(?:on|at|for|from|this|next)\s*$", "", title.strip(), flags=re.I).strip(" ,.;:-")
    title = re.sub(r"^(?:for|to)\s+", "", title, flags=re.I)
    title = re.sub(r"^(?:a|an|the|my|our)\s+", "", title, flags=re.I)
    if not title or len(title) > 120:
        return None
    if all_day and start_t is None:
        start = datetime.combine(day, time(0, 0), tzinfo=now.tzinfo)
        return ParsedEvent(title[0].upper() + title[1:], start, None, True, location, calendar)
    start = datetime.combine(day, start_t, tzinfo=now.tzinfo)
    end = None
    if end_t is not None:
        end = datetime.combine(day, end_t, tzinfo=now.tzinfo)
        if end <= start:
            end += timedelta(hours=12) if end_t.hour < 12 else timedelta(days=1)
    elif duration is not None:
        end = start + duration
    if start < now - timedelta(minutes=5):
        return None
    return ParsedEvent(title[0].upper() + title[1:], start, end, False, location, calendar)
