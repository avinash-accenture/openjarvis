# ruff: noqa: E501
"""Understand "remind me to X at/in/on ..." without the model.

Returns the reminder text and when it is due. Anything it can't read
confidently returns None, so the question goes to the assistant instead of
being guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Optional

_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

_REMIND = re.compile(
    r"^(?:hey\s+\w+[,\s]+)?(?:please\s+|can you\s+|could you\s+)?"
    r"(?:remind me|set a reminder|add a reminder|create a reminder)"
    r"(?:\s+(?:to|that|about|for))?\s+(?P<rest>.+?)[.!]*$",
    re.IGNORECASE,
)
_IN = re.compile(
    r"\b(?:in|after)\s+(?P<n>\d+|an?|half an?)\s*(?P<unit>minutes?|mins?|hours?|hrs?|days?)\b",
    re.IGNORECASE,
)
_AT = re.compile(
    r"\bat\s+(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<ap>a\.?m\.?|p\.?m\.?)?\b|"
    r"\b(?P<h2>\d{1,2})(?::(?P<m2>\d{2}))?\s*(?P<ap2>a\.?m\.?|p\.?m\.?)\b|"
    r"\bat\s+(?P<word>noon|midnight)\b",
    re.IGNORECASE,
)
_PARTS = {"morning": time(9, 0), "afternoon": time(14, 0), "evening": time(18, 0), "tonight": time(20, 0)}


@dataclass
class ParsedReminder:
    title: str
    due: Optional[datetime]


def _clock(match: re.Match) -> Optional[time]:
    if match.group("word"):
        return time(12, 0) if match.group("word").lower() == "noon" else time(0, 0)
    hour = int(match.group("h") or match.group("h2"))
    minute = int(match.group("m") or match.group("m2") or 0)
    meridiem = (match.group("ap") or match.group("ap2") or "").lower().replace(".", "")
    if hour > 23 or minute > 59:
        return None
    if meridiem == "pm" and hour < 12:
        hour += 12
    elif meridiem == "am" and hour == 12:
        hour = 0
    elif not meridiem and 1 <= hour <= 7:
        hour += 12  # "at 6" means 6 pm for a reminder
    return time(hour, minute)


def parse(question: str, now: datetime) -> Optional[ParsedReminder]:
    match = _REMIND.match(question.strip())
    if not match:
        return None
    rest = match.group("rest").strip()
    lowered = rest.lower()
    due: Optional[datetime] = None
    used: list[tuple[int, int]] = []

    relative = _IN.search(rest)
    if relative:
        amount = relative.group("n").lower()
        n = 0.5 if amount.startswith("half") else 1 if amount in ("a", "an") else int(amount)
        unit = relative.group("unit").lower()
        delta = (
            timedelta(minutes=n) if unit.startswith("m")
            else timedelta(hours=n) if unit.startswith("h")
            else timedelta(days=n)
        )
        due = now + delta
        used.append(relative.span())
    else:
        day = now.date()
        day_words = re.search(r"\b(today|tonight|tomorrow|day after tomorrow)\b", lowered)
        weekday = re.search(r"\b(?:on\s+|next\s+|this\s+)?(" + "|".join(_WEEKDAYS) + r")\b", lowered)
        if day_words:
            word = day_words.group(1)
            day = now.date() + timedelta(days={"today": 0, "tonight": 0, "tomorrow": 1}.get(word, 2))
            used.append(day_words.span())
        elif weekday:
            target = _WEEKDAYS.index(weekday.group(1))
            ahead = (target - now.weekday()) % 7 or 7
            day = now.date() + timedelta(days=ahead)
            used.append(weekday.span())
        clock_match = _AT.search(rest)
        clock = _clock(clock_match) if clock_match else None
        if (clock is not None and clock.hour < 12 and clock_match and not (clock_match.group("ap") or clock_match.group("ap2"))
                and re.search(r"\b(?:tonight|this evening|in the evening|this afternoon|in the afternoon)\b", lowered)):
            clock = time(clock.hour + 12, clock.minute)  # "tonight at 8" is 8 pm
        if clock_match:
            if clock is None:
                return None
            used.append(clock_match.span())
        else:
            part = re.search(r"\b(?:in the\s+|this\s+)?(morning|afternoon|evening|tonight)\b", lowered)
            if part:
                clock = _PARTS[part.group(1)]
                used.append(part.span())
        if clock is not None:
            due = datetime.combine(day, clock, tzinfo=now.tzinfo)
            if due <= now and not (day_words or weekday):
                due += timedelta(days=1)  # "at 6pm" after 6pm means tomorrow
        elif day_words or weekday:
            due = datetime.combine(day, time(9, 0), tzinfo=now.tzinfo)

    title = rest
    for start, end in sorted(used, reverse=True):
        title = title[:start] + " " + title[end:]
    title = re.sub(r"\s+", " ", title)
    title = re.sub(r"\b(?:on|at|in|by|this|next)\s*$", "", title.strip(), flags=re.IGNORECASE)
    title = title.strip(" ,.;:-")
    title = re.sub(r"^(?:to|that|about)\s+", "", title, flags=re.IGNORECASE)
    if not title:
        return None
    if due is not None and due <= now:
        return None
    return ParsedReminder(title=title[0].upper() + title[1:], due=due)
