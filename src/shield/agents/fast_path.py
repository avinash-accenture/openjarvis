# ruff: noqa: E501
"""Answer common personal questions directly, without the language model.

On a CPU-only Mac every model round-trip costs tens of seconds, and a small
model can loop on tool calls. Questions with a recognisable shape are
answered by calling the read-only lookup directly and filling a fixed
template: instant, cited, and unable to invent anything.

Recognised (anything else goes to the agent):

* events on a day or range: today, tomorrow, yesterday, a weekday,
  "this/next week", "this weekend", "next N days", "December 3", 2026-12-03
* "when is <name>'s birthday/anniversary", "upcoming birthdays"
* "read/show my latest email from <sender>"
* "any unread email (from <sender>)?"
* "find emails about <topic>"
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Callable, List, Optional, Tuple

_WEEKDAYS = [
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
]
_MONTHS = {
    m: i
    for i, names in enumerate(
        [
            ("january", "jan"),
            ("february", "feb"),
            ("march", "mar"),
            ("april", "apr"),
            ("may",),
            ("june", "jun"),
            ("july", "jul"),
            ("august", "aug"),
            ("september", "sep", "sept"),
            ("october", "oct"),
            ("november", "nov"),
            ("december", "dec"),
        ],
        1,
    )
    for m in names
}
_CALENDAR_WORDS = re.compile(
    r"\b(calendar|events?|schedule|agenda|meetings?|appointments?|plans?|"
    r"busy|free|what do i have|what have i got|what'?s on)\b"
)
_MAIL_WORDS = re.compile(r"\b(e-?mails?|mails?|messages?|inbox)\b")


@dataclass
class FastAnswer:
    text: str
    intent: str
    sources: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Date ranges
# ---------------------------------------------------------------------------


def date_range(question: str, today: date) -> Optional[Tuple[date, date, str]]:
    """(start, end, label) for a date expression in *question*, if any."""
    q = question.lower()
    if re.search(r"\btoday\b|\btonight\b|\bthis (morning|afternoon|evening)\b", q):
        return today, today, "today"
    if re.search(r"\bday after tomorrow\b", q):
        d = today + timedelta(days=2)
        return d, d, f"on {_day_label(d)}"
    if re.search(r"\btomorrow\b", q):
        d = today + timedelta(days=1)
        return d, d, "tomorrow"
    if re.search(r"\byesterday\b", q):
        d = today - timedelta(days=1)
        return d, d, "yesterday"
    match = re.search(r"\bnext (\d{1,2}) days\b", q)
    if match:
        n = max(1, min(int(match.group(1)), 31))
        return today, today + timedelta(days=n - 1), f"over the next {n} days"
    if re.search(r"\bthis weekend\b|\bweekend\b", q):
        sat = today + timedelta(days=(5 - today.weekday()) % 7)
        if today.weekday() == 6:  # Sunday: the weekend is today
            sat = today - timedelta(days=1)
        return max(sat, today), sat + timedelta(days=1), "this weekend"
    if re.search(r"\bnext week\b", q):
        monday = today + timedelta(days=7 - today.weekday())
        return monday, monday + timedelta(days=6), "next week"
    if re.search(r"\bthis week\b|\bthe week\b|\brest of the week\b", q):
        return today, today + timedelta(days=6 - today.weekday()), "this week"
    match = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", q)
    if match:
        try:
            d = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
            return d, d, f"on {_day_label(d)}"
        except ValueError:
            return None
    match = re.search(
        r"\b("
        + "|".join(sorted(_MONTHS, key=len, reverse=True))
        + r")\.? (\d{1,2})(?:st|nd|rd|th)?\b",
        q,
    )
    if match:
        try:
            d = date(today.year, _MONTHS[match.group(1)], int(match.group(2)))
        except ValueError:
            return None
        if d < today - timedelta(days=31):
            d = d.replace(year=today.year + 1)
        return d, d, f"on {_day_label(d)}"
    match = re.search(r"\b(next |this |on )?(" + "|".join(_WEEKDAYS) + r")\b", q)
    if match:
        delta = (_WEEKDAYS.index(match.group(2)) - today.weekday()) % 7
        if match.group(1) == "next " and delta == 0:
            delta = 7
        d = today + timedelta(days=delta)
        return d, d, "today" if delta == 0 else f"on {_day_label(d)}"
    return None


def _day_label(d: date) -> str:
    return f"{d.strftime('%A, %B')} {d.day}"


def _time(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


# ---------------------------------------------------------------------------
# Answers
# ---------------------------------------------------------------------------


def _calendar_answer(start: date, end: date, label: str) -> FastAnswer:
    from shield.tools.digest_collect import is_special_event
    from shield.tools.personal_data import event_id, events_between

    docs = [d for d in events_between(start, end) if not is_special_event(d)]
    special = [d for d in events_between(start, end) if is_special_event(d)]
    if not docs and not special:
        return FastAnswer(f"You have nothing on your calendar {label}.", "calendar")
    lines = []
    multi_day = start != end
    current_day = None
    for doc in docs + special:
        meta = doc.metadata or {}
        when = _parse(meta.get("start", ""))
        day = when.date() if when else start
        if multi_day and day != current_day:
            current_day = day
            lines.append(f"{_day_label(day)}:")
        if meta.get("all_day"):
            slot = "All day"
        elif when:
            end_dt = _parse(meta.get("end", ""))
            slot = _time(when) + (
                f"–{_time(end_dt)}" if end_dt and end_dt.date() == when.date() else ""
            )
        else:
            slot = "Time unknown"
        item = f"- {slot}: {doc.title}"
        if meta.get("location"):
            item += f" @ {meta['location']}"
        lines.append(f"{item} [{event_id(doc.doc_id)}]")
    count = len(docs) + len(special)
    head = f"{label[0].upper()}{label[1:]} you have {count} item{'s' if count != 1 else ''}:"
    return FastAnswer(
        head + "\n" + "\n".join(lines),
        "calendar",
        [event_id(d.doc_id) for d in docs + special],
    )


def _parse(value: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        try:
            return datetime.combine(
                date.fromisoformat(str(value)[:10]), datetime.min.time()
            )
        except ValueError:
            return None


_BIRTHDAY = [
    re.compile(
        r"when(?:'s| is| was)\s+(?P<name>.+?)\s+(?P<kind>birthday|bday|b-day|anniversary)\b"
    ),
    re.compile(
        r"(?P<kind>birthday|bday|anniversary)\s+(?:of|for)\s+(?P<name>[\w .'’-]+?)\s*\??$"
    ),
    re.compile(r"when\s+(?:is|was)\s+(?P<name>.+?)\s+born\b"),
]


def _special_answer(question: str) -> Optional[FastAnswer]:
    from shield.tools.personal_data import event_id, find_special_events

    q = question.lower().strip()
    if re.search(
        r"\b(upcoming|coming up|next few|this month|soon)\b.*\b(birthdays|anniversaries)\b",
        q,
    ) or re.search(
        r"\b(any|which|whose)\b.*\b(birthdays?|anniversar(y|ies))\b.*\b(coming|upcoming|soon|week|month)\b",
        q,
    ):
        days = 30 if "month" in q else 14
        docs = find_special_events("", days)
        if not docs:
            return FastAnswer(
                f"No birthdays or anniversaries in the next {days} days.", "special"
            )
        lines = [
            f"- {_day_label(_parse(d.metadata.get('start', '')).date())}: {d.title} [{event_id(d.doc_id)}]"
            for d in docs
        ]
        return FastAnswer(
            f"Coming up in the next {days} days:\n" + "\n".join(lines),
            "special",
            [event_id(d.doc_id) for d in docs],
        )
    for pattern in _BIRTHDAY:
        match = pattern.search(q)
        if not match:
            continue
        # Same offsets in the original text, so the user's capitalisation stays.
        raw = question.strip()[match.start("name") : match.end("name")]
        raw = re.sub(r"['’]s$", "", raw.strip(" ?'’")).strip(" '’")
        name = re.sub(r"^(my|our|the)\s+", "", raw, flags=re.IGNORECASE)
        kind = (
            "anniversary"
            if "anniversary" in match.groupdict().get("kind", "") or "anniversary" in q
            else "birthday"
        )
        if name.lower() in {"my", "our", ""}:
            name = ""
        docs = find_special_events(name or kind, 366)
        if not docs:
            who = f"{name}'s " if name else "your "
            return FastAnswer(
                f"I couldn't find {who}{kind} in your calendar in the next year.",
                "special",
            )
        first = docs[0]
        when = _parse(first.metadata.get("start", ""))
        return FastAnswer(
            f"{first.title} is on {_day_label(when.date())} [{event_id(first.doc_id)}].",
            "special",
            [event_id(first.doc_id)],
        )
    return None


_LATEST = re.compile(
    r"\b(?:latest|last|most recent|newest|recent)\s+(?:e-?mail|mail|message)\s+"
    r"(?:from|by)\s+(?P<who>[\w .&'’@-]+?)\s*(?:\?|$|\bsay\b|\babout\b)"
)
_UNREAD = re.compile(
    r"\bunread\b.*?\b(?:e-?mails?|mails?|messages?)\b(?:\s+from\s+(?P<who>[\w .&'’@-]+?))?\s*\??$"
)
_ABOUT = re.compile(
    r"\b(?:find|search(?: for)?|look for|show(?: me)?|any)\s+(?:my\s+)?(?:e-?mails?|mails?|messages?)\s+"
    r"(?:about|regarding|re|on|mentioning)\s+(?P<topic>.+?)\s*\??$"
)


def _mail_answer(
    question: str, summarize: Optional[Callable[[Any], Optional[str]]]
) -> Optional[FastAnswer]:
    from shield.connectors.apple_mail_search import search_messages
    from shield.tools.personal_data import latest_email

    q = question.lower().strip()
    match = _LATEST.search(q)
    if match:
        who = match.group("who").strip(" .?'’")
        ref = latest_email(sender=who)
        if ref is None:
            return FastAnswer(
                f"I found no email from {who} in the last 180 days.", "mail"
            )
        head = (
            f'Your latest email from {who} [{ref.message_id}]: "{ref.subject}", '
            f"from {ref.sender}, {ref.account}, {_day_label(ref.received.date())} "
            f"at {_time(ref.received)}."
        )
        detail = ""
        if ref.body_available and (ref.body or "").strip():
            summary = summarize(ref) if summarize else None
            if summary:
                detail = f"\nSummary: {summary}"
            else:
                from shield.tools.digest_collect import _sanitize_email_preview

                preview = _sanitize_email_preview(ref.body, 600)
                words = preview.split()
                detail = (
                    "\nPreview: "
                    + " ".join(words[:80])
                    + ("…" if len(words) > 80 else "")
                )
        else:
            detail = "\nThe message text is not downloaded to this Mac yet."
        return FastAnswer(head + detail, "mail", [ref.message_id])

    match = _UNREAD.search(q)
    if match:
        who = (match.group("who") or "").strip(" .?'’")
        refs = search_messages("", sender=who, unread_only=True, days_back=30, limit=10)
        scope = f" from {who}" if who else ""
        if not refs:
            return FastAnswer(f"No unread email{scope} in the last 30 days.", "mail")
        return FastAnswer(
            f"{len(refs)}{'+' if len(refs) == 10 else ''} unread email{'s' if len(refs) != 1 else ''}{scope}:\n"
            + "\n".join(_mail_line(r) for r in refs),
            "mail",
            [r.message_id for r in refs],
        )

    match = _ABOUT.search(q)
    if match and _MAIL_WORDS.search(q):
        topic = match.group("topic").strip(" .?'’")
        refs = search_messages(topic, days_back=180, limit=5, search_bodies=True)
        if not refs:
            return FastAnswer(
                f"I found no email about {topic} in the last 180 days.", "mail"
            )
        return FastAnswer(
            f"Emails about {topic}, newest first:\n"
            + "\n".join(_mail_line(r) for r in refs),
            "mail",
            [r.message_id for r in refs],
        )
    return None


def _mail_line(ref: Any) -> str:
    return (
        f'- {_day_label(ref.received.date())} {_time(ref.received)}: "{ref.subject}" '
        f"from {ref.sender} ({ref.account}) [{ref.message_id}]"
    )


#: Requests to do something (Phase 5 actions) are left to the agent.
_ACTION_COMMAND = re.compile(
    r"^(?:hey\s+\w+[,\s]+)?(?:please\s+|can you\s+|could you\s+|would you\s+|"
    r"will you\s+|i want you to\s+|i need you to\s+|help me\s+|go ahead and\s+)?"
    r"(?:send|reply|respond|draft|write|compose|forward|schedule|book|add|create|"
    r"put|set up|invite|remind|move|reschedule|change|update|rename|cancel|"
    r"postpone|email|mail)\b"
)


def answer(
    question: str,
    *,
    today: date,
    summarize: Optional[Callable[[Any], Optional[str]]] = None,
) -> Optional[FastAnswer]:
    """A direct answer for a recognised question, or None to use the agent."""
    q = (question or "").strip()
    if not q or len(q) > 300:
        return None
    lowered = q.lower()
    if _ACTION_COMMAND.search(lowered):
        return None  # "send/schedule/remind ..." needs the agent to propose it
    try:
        if _MAIL_WORDS.search(lowered):
            return _mail_answer(q, summarize)
        if re.search(r"\b(birthdays?|bday|anniversar(y|ies)|born)\b", lowered):
            return _special_answer(q)
        if _CALENDAR_WORDS.search(lowered):
            span = date_range(q, today)
            if span:
                return _calendar_answer(*span)
    except PermissionError as exc:
        return FastAnswer(str(exc), "error")
    except RuntimeError as exc:
        return FastAnswer(f"I couldn't read your data: {exc}", "error")
    return None
