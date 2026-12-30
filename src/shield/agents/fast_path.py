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
* "what's the weather on Saturday, will it affect my plans?" (weather_plans)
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
    r"busy|free|what do i have|what have i got|what'?s on|"
    r"(?:do|did) i have anything|have i got anything|anything on)\b"
)
_MAIL_WORDS = re.compile(r"\b(e-?mails?|mails?|messages?|inbox)\b")
# "What did I send to Priya?", "did I reply to ...": mail without a mail word.
_SENT_ASK = re.compile(r"\b(?:what|did|have)\s+(?:did\s+)?i\s+(?:send|sent|email|emailed|reply|replied|respond|responded)\b")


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
    # "on the 24th": the next 24th, this month or the next.
    match = re.search(r"\b(?:on\s+)?the\s+(\d{1,2})(?:st|nd|rd|th)\b", q)
    if match:
        number = int(match.group(1))
        for ahead in (0, 1, 2):
            year, month = today.year + (today.month - 1 + ahead) // 12, (today.month - 1 + ahead) % 12 + 1
            try:
                d = date(year, month, number)
            except ValueError:
                continue
            if d >= today:
                return d, d, f"on {_day_label(d)}"
    return None


def _day_label(d: date) -> str:
    return f"{d.strftime('%A, %B')} {d.day}"


def _time(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


# ---------------------------------------------------------------------------
# Answers
# ---------------------------------------------------------------------------


def _calendar_answer(
    start: date, end: date, label: str, today: Optional[date] = None
) -> FastAnswer:
    """"There is 1 upcoming event on Sun at 4:30p at Bass Pro Shops,
    Sayreville, NJ: Fishing. The forecast is 32°F with clear skies." """
    from shield.tools.digest_collect import is_special_event
    from shield.tools.personal_data import event_id, events_between

    today = today or date.today()
    if start == end:
        label = _short_day_label(start, today)
    docs = [d for d in events_between(start, end) if not is_special_event(d)]
    special = [d for d in events_between(start, end) if is_special_event(d)]
    if not docs and not special:
        return FastAnswer(f"You have nothing on your calendar {label}.", "calendar")
    from shield.agents.event_weather import forecasts

    weather = forecasts(
        [
            (d.doc_id, str((d.metadata or {}).get("location") or ""), (d.metadata or {}).get("start", ""), bool((d.metadata or {}).get("all_day")))
            for d in docs
        ],
        today=today,
    )

    def slot(meta: dict) -> str:
        when = _parse(meta.get("start", ""))
        if meta.get("all_day"):
            return "all day"
        return _short_time(when) if when else "time unknown"

    def forecast(doc: Any) -> str:
        text = weather.get(doc.doc_id)
        if not text:
            return ""
        if not text.startswith("high "):
            text = text.replace(", ", " with ", 1)  # "32°F with clear skies"
        return f". The forecast is {text}"

    events = docs + special
    count = len(events)
    upcoming = "upcoming " if end >= today else ""
    noun = f"{count} {upcoming}event{'s' if count != 1 else ''}"
    if count == 1:
        doc = events[0]
        meta = doc.metadata or {}
        when = slot(meta)
        place = f" at {_one_line(meta['location'])}" if meta.get("location") else ""
        timing = " (all day)" if when == "all day" else f" at {when}"
        day = ""
        if start != end:  # "this weekend on Sat at 4:30p"
            began = _parse(meta.get("start", ""))
            day = " " + _short_day_label(began.date() if began else start, today)
        text = (
            f"There is {noun} {label}{day}{timing}{place}: {doc.title} "
            f"[{event_id(doc.doc_id)}]{forecast(doc)}."
        )
        return FastAnswer(text, "calendar", [event_id(doc.doc_id)])

    lines = []
    multi_day = start != end
    current_day = None
    for doc in events:
        meta = doc.metadata or {}
        when = _parse(meta.get("start", ""))
        day = when.date() if when else start
        if multi_day and day != current_day:
            current_day = day
            lines.append(f"{_short_day_label(day, today, bare=True)}:")
        item = f"- {slot(meta)}: {doc.title}"
        if meta.get("location"):
            item += f" at {_one_line(meta['location'])}"
        item += f" [{event_id(doc.doc_id)}]{forecast(doc)}"
        lines.append(item)
    head = f"There are {noun} {label}:"
    return FastAnswer(
        head + "\n" + "\n".join(lines),
        "calendar",
        [event_id(d.doc_id) for d in events],
    )


def _short_time(dt: datetime) -> str:
    """4:30 PM -> "4:30p", 10:00 AM -> "10a"."""
    hour = dt.hour % 12 or 12
    minutes = f":{dt.minute:02d}" if dt.minute else ""
    return f"{hour}{minutes}{'a' if dt.hour < 12 else 'p'}"


def _short_day_label(d: date, today: date, bare: bool = False) -> str:
    """"today", "tomorrow", "on Sun", "on Sun, Dec 13" (bare: without "on")."""
    delta = (d - today).days
    if delta == 0:
        text = "today"
    elif delta == 1:
        text = "tomorrow"
    elif delta == -1:
        text = "yesterday"
    elif 0 < delta < 7:
        text = d.strftime("%a")
    else:
        text = f"{d.strftime('%a, %b')} {d.day}"
    if bare:
        return text[0].upper() + text[1:]
    return text if delta in (0, 1, -1) else f"on {text}"


def _one_line(text: str) -> str:
    """An address on one line: lines joined with commas."""
    return ", ".join(p.strip() for p in str(text).splitlines() if p.strip())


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
    r"\bunread\b.*?\b(?:e-?mails?|mails?|messages?)\b(?:\s+from\s+(?P<who>[\w .&'’@-]+?))?"
    r"(?:\s+(?:in|on|at)\s+(?:my\s+|the\s+)?[\w .'’-]+?)?(?:\s+(?:do|have)\s+i\s+(?:have|got))?\s*\??$"
)
# "Any emails from Maya's school?", "show me emails from Jordan"
_FROM_ANY = re.compile(
    r"\b(?:any|show(?: me)?|find|recent|new|what)\s+(?:new\s+|recent\s+)?(?:e-?mails?|mails?|messages?)\s+"
    r"(?:from|by)\s+(?P<who>[\w .&'’@-]+?)\s*(?:\bthis week\b|\blately\b|\brecently\b)?\s*\??$"
)
_ABOUT = re.compile(
    r"\b(?:find|search(?: for)?|look for|show(?: me)?|any)\s+(?:my\s+|in\s+my\s+)?(?:e-?mails?|mails?|messages?|inbox)\s+"
    r"(?:about|regarding|re|on|mentioning|for)\s+(?P<topic>.+?)\s*\??$"
)


_IMPORTANT = re.compile(
    r"\b(important|urgent|need(?:s)? (?:my )?attention|need to (?:reply|respond|act|know)|"
    r"anything new|what'?s new|catch me up|worth reading)\b",
    re.IGNORECASE,
)

_CATEGORY_WORDS = {
    "ACTION_REQUIRED": "needs action",
    "TIME_SENSITIVE": "time-sensitive",
    "REVIEW": "worth a look",
}


def _mail_window(question: str, now: datetime) -> Tuple[datetime, str]:
    """Since when, and how to say it: this morning/today/yesterday/24 hours."""
    q = question.lower()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if "yesterday" in q:
        return midnight - timedelta(days=1), "since yesterday morning"
    if "this morning" in q or "today" in q or "tonight" in q:
        return midnight, "today" if "today" in q else "since midnight"
    return now - timedelta(hours=24), "in the last 24 hours"


def important_email(since: datetime, limit: int = 6) -> Tuple[int, List[Tuple[Any, Any]]]:
    """(messages received since *since*, the important ones, most important first).

    Uses the same local, rule-based ranking as the morning briefing; marketing
    is never "important".
    """
    from shield.connectors.apple_mail import AppleMailConnector
    from shield.tools.digest_collect import mail_priority
    from shield.tools.mail_classifier import classify_mail_document

    connector = AppleMailConnector()
    docs = list(connector.sync(since=since))
    error = getattr(connector, "_error", None)
    if isinstance(error, str) and error and not docs:
        raise RuntimeError(error)
    ranked = []
    for doc in docs:
        try:
            item = classify_mail_document(doc)
        except Exception:  # noqa: BLE001
            continue
        if item.category in _CATEGORY_WORDS:
            ranked.append((doc, item))
    ranked.sort(key=lambda pair: (mail_priority(pair[1]), -pair[0].timestamp.timestamp()))
    return len(docs), ranked[:limit]


def _message_ref(doc: Any) -> str:
    return "m" + str(doc.doc_id).rsplit(":", 1)[-1]


def _important_answer(question: str, now: datetime) -> FastAnswer:
    since, when = _mail_window(question, now)
    total, important = important_email(since)
    if total == 0:
        return FastAnswer(f"No email arrived {when}.", "mail")
    if not important:
        return FastAnswer(
            f"{total} email{'s' if total != 1 else ''} arrived {when}; none look "
            "important (newsletters, receipts and updates).",
            "mail",
        )
    lines = []
    refs = []
    for doc, item in important:
        ref = _message_ref(doc)
        refs.append(ref)
        account = doc.metadata.get("account", "")
        detail = (item.safe_summary or "").strip()
        lines.append(
            f"- {doc.title} — from {doc.metadata.get('sender_name') or doc.author}"
            + (f" ({account})" if account else "")
            + f": {_CATEGORY_WORDS[item.category]}"
            + (f". {detail}" if detail and detail.lower() != doc.title.lower() else "")
            + f" [{ref}]"
        )
    return FastAnswer(
        f"{total} email{'s' if total != 1 else ''} arrived {when}. "
        f"{len(important)} look{'s' if len(important) == 1 else ''} important:\n"
        + "\n".join(lines),
        "mail",
        refs,
    )


def _mail_answer(
    question: str,
    summarize: Optional[Callable[[Any], Optional[str]]],
    now: Optional[datetime] = None,
) -> Optional[FastAnswer]:
    from shield.connectors.apple_mail_search import search_messages
    from shield.tools.personal_data import latest_email

    q = question.lower().strip()
    if _IMPORTANT.search(q) and not _LATEST.search(q):
        if now is None:
            from shield.tools.personal_data import _tz

            now = datetime.now(_tz())
        return _important_answer(question, now)
    account = mentioned_account(question)
    if _SENT.search(q):
        return _sent_answer(question, account)
    if account and (_LATEST_WORD.search(q) or q.startswith("read")):
        return _account_latest_answer(question, account, summarize)
    match = _LATEST.search(q)
    if match:
        who = match.group("who").strip(" .?'’")
        linked = _linked_mail(who, limit=1)
        if linked is not None:
            who, found = linked
            ref = found[0] if found else None
        else:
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
        if _wants_reading(q):
            pass  # read out in full below; no slow model summary
        elif ref.body_available and (ref.body or "").strip():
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
        if _wants_reading(q):
            detail = _reading(ref)
        return FastAnswer(head + detail, "mail", [ref.message_id])

    match = _UNREAD.search(q)
    if match:
        who = (match.group("who") or "").strip(" .?'’")
        if account and _covers(who, account):
            who = ""
        linked = _linked_mail(who, unread_only=True, days_back=30, account=account or "") if who else None
        if linked is not None:
            who, refs = linked
        else:
            refs = search_messages(
                "", sender=who, account=account or "", unread_only=True, days_back=30, limit=10
            )
        scope = (f" from {who}" if who else "") + (f" in {account}" if account else "")
        if not refs:
            return FastAnswer(f"No unread email{scope} in the last 30 days.", "mail")
        return FastAnswer(
            f"{len(refs)}{'+' if len(refs) == 10 else ''} unread email{'s' if len(refs) != 1 else ''}{scope}:\n"
            + "\n".join(_mail_line(r) for r in refs),
            "mail",
            [r.message_id for r in refs],
        )

    match = _FROM_ANY.search(q)
    if match:
        who = match.group("who").strip(" .?'’")
        linked = _linked_mail(who, days_back=30, account=account or "")
        if linked is not None:
            who, refs = linked
        else:
            refs = search_messages("", sender=who, account=account or "", days_back=30, limit=10)
        if not refs:
            return FastAnswer(f"No email from {who} in the last 30 days.", "mail")
        return FastAnswer(
            f"Email from {who} in the last 30 days, newest first:\n" + "\n".join(_mail_line(r) for r in refs),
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


_SENT = re.compile(
    r"\b(?:sent|i (?:sent|send|wrote|emailed|mailed)|i (?:replied|reply|respond|responded)|my (?:last |latest )?reply)\b"
)
_LATEST_WORD = re.compile(r"\b(?:latest|last|most recent|newest|recent)\b")
_TO = re.compile(
    r"\b(?:sent|send|wrote|emailed|mailed|replied|reply)\s+(?:an?\s+|the\s+)?(?:e-?mail\s+|message\s+)?to\s+"
    r"(?P<who>[\w .&'’@-]+?)\s*(?:\?|$|\bfrom\b|\bin\b|\bon\b|\bon my\b|\babout\b|\busing\b)"
    r"|\bto\s+(?P<who2>[\w .&'’@-]+?)\s*(?:\?|$|\bfrom\b|\bin\b|\babout\b)"
)
_PROVIDERS = {"gmail", "yahoo", "icloud", "outlook", "hotmail", "aol", "proton", "exchange"}


def _tokens(text: str) -> List[str]:
    text = text.lower().replace("’", "'").replace("'s ", " ").replace("g-mail", "gmail")
    text = re.sub(r"\be[- ]mail\b", "email", text)
    return re.findall(r"[a-z0-9]+", text)


def _covers(text: str, account: str) -> bool:
    words = set(_tokens(text)) - {"account", "inbox", "my", "the", "mailbox"}
    return bool(words) and words <= set(_tokens(account))


def mentioned_account(question: str) -> Optional[str]:
    """The Mail account named in *question* ("from Avi Gmail account"), by
    the names shown in `shield mail doctor` (set with `shield mail name`)."""
    try:
        from shield.connectors import apple_mail

        names = [a.name for a in apple_mail.accounts()]
    except Exception:  # noqa: BLE001
        return None
    words = _tokens(question)
    best: Optional[str] = None
    for name in names:
        target = _tokens(name)
        if not target:
            continue
        for i in range(len(words) - len(target) + 1):
            if words[i : i + len(target)] != target:
                continue
            after = words[i + len(target)] if i + len(target) < len(words) else ""
            specific = (
                len(target) > 1
                or after in {"account", "inbox", "mailbox"}
                or target[0] in _PROVIDERS
            )
            if specific and (best is None or len(name) > len(best)):
                best = name
    return best


def _wants_reading(q: str) -> bool:
    return bool(re.search(r"^(?:can you |could you |please )?read\b|\bread (?:it|me|out|aloud)\b|\bwhat does it say\b", q))


def _reading(ref: Any, words_max: int = 300) -> str:
    """The message text, to read out in full (up to about two minutes)."""
    if not ref.body_available or not (ref.body or "").strip():
        return "\nThe message text is not downloaded to this Mac yet."
    from shield.tools.digest_collect import _sanitize_email_preview

    text = _sanitize_email_preview(ref.body, 6000)
    # Drop the quoted earlier message in a reply ("On Tue, X wrote: ...").
    text = re.split(r"\s(?:On .{5,80}? wrote:|-{2,}\s*Original Message|From: .{3,80}? Sent:)", text, maxsplit=1)[0]
    words = text.split()
    more = len(words) > words_max
    return "\nIt says: " + " ".join(words[:words_max]) + ("… (it goes on; ask me to summarise it)" if more else "")


def _sent_answer(question: str, account: Optional[str]) -> FastAnswer:
    from shield.connectors.apple_mail_search import search_sent, with_body

    q = question.lower()
    match = _TO.search(q)
    who = ((match.group("who") or match.group("who2")) if match else "") or ""
    who = who.strip(" .?'’")
    # "the landlord's email" -> "landlord"
    who = re.sub(r"^(?:the|my)\s+|(?:'s|’s)?\s+(?:e-?mail|message|mail)s?$", "", who).strip()
    if account and _covers(who, account):
        who = ""
    refs = search_sent(account=account or "", to=who, limit=1)
    where = f" from {account}" if account else ""
    to = f" to {who}" if who else ""
    if not refs:
        return FastAnswer(f"I found no email you sent{to}{where} in the last year.", "mail")
    ref = with_body(refs[0])
    recipients = ", ".join(ref.recipients[:3]) + (" and others" if len(ref.recipients) > 3 else "")
    head = (
        f'Your last sent email{where or f" ({ref.account})"} [{ref.message_id}]: "{ref.subject}"'
        + (f", to {recipients}" if recipients else "")
        + f", {_day_label(ref.received.date())} at {_time(ref.received)}."
    )
    return FastAnswer(head + _reading(ref), "mail", [ref.message_id])


def _account_latest_answer(
    question: str, account: str, summarize: Optional[Callable[[Any], Optional[str]]]
) -> FastAnswer:
    from shield.connectors.apple_mail_search import search_messages, with_body

    q = question.lower()
    match = re.search(r"\bfrom\s+(?P<who>[\w .&'’@-]+?)\s*(?:\?|$|\bin\b|\bon\b|\babout\b)", q)
    who = (match.group("who").strip(" .?'’") if match else "")
    if _covers(who, account) or who in {"my", "the"}:
        who = ""
    from shield.connectors import apple_mail

    own = {a.lower() for a in apple_mail._own_addresses()}
    # Gmail keeps what you sent in All Mail too: "latest email" means received.
    refs = [
        r for r in search_messages("", sender=who, account=account, days_back=180, limit=10)
        if r.sender.lower() not in own
    ][:1]
    sender = f" from {who}" if who else ""
    if not refs:
        return FastAnswer(f"I found no email{sender} in {account} in the last 180 days.", "mail")
    ref = with_body(refs[0])
    head = (
        f'Your latest email{sender} in {account} [{ref.message_id}]: "{ref.subject}", '
        f"from {ref.sender}, {_day_label(ref.received.date())} at {_time(ref.received)}."
    )
    if _wants_reading(q):
        return FastAnswer(head + _reading(ref), "mail", [ref.message_id])
    summary = summarize(ref) if summarize and ref.body_available else None
    detail = f"\nSummary: {summary}" if summary else _reading(ref, 80).replace("It says:", "Preview:")
    return FastAnswer(head + detail, "mail", [ref.message_id])


def _linked_mail(who: str, **kwargs: Any) -> Optional[tuple]:
    """(name, refs) for mail from whoever about-me links to *who* (their
    email facts), or None to search by the words as before."""
    try:
        from shield.ontology.links import search_linked

        return search_linked(who, **kwargs)
    except Exception:  # noqa: BLE001 - about-me never breaks mail answers
        return None


def _sender_tag(address: str, display: str = "") -> str:
    try:
        from shield.ontology.links import link_sender

        link = link_sender(address, display)
    except Exception:  # noqa: BLE001
        return ""
    return f" — {link.entities[0].name}" if link.found else ""


def _mail_line(ref: Any) -> str:
    return (
        f'- {_day_label(ref.received.date())} {_time(ref.received)}: "{ref.subject}" '
        f"from {ref.sender}{_sender_tag(ref.sender, getattr(ref, 'sender_name', ''))} ({ref.account}) [{ref.message_id}]"
    )


# ---------------------------------------------------------------------------
# Memory (Phase 6): "remember that ...", "what do you remember", "forget ..."
# ---------------------------------------------------------------------------

_REMEMBER_THAT = re.compile(
    r"^(?:please\s+|can you\s+|could you\s+)?"
    r"(?:remember|keep in mind|don'?t forget)"
    r"(?:\s+that|\s*:|\s*,)?\s+(?P<text>.+?)[.!]*$",
    re.IGNORECASE,
)
_RECALL = re.compile(
    r"^(?:what|anything)\s+(?:else\s+)?(?:(?:do|did|have)\s+)?you\s+"
    r"(?:remember|know|remembered|noted)(?:ed)?"
    r"(?:\s+(?:about|on|regarding)\s+(?P<topic>.+?))?\s*\??$",
    re.IGNORECASE,
)
_FORGET = re.compile(
    r"^(?:please\s+)?(?:forget|(?:delete|remove|erase)\s+(?:the\s+|that\s+)?"
    r"memor(?:y|ies))\s+(?:that\s+|about\s+|of\s+|what you know about\s+)?"
    r"(?P<what>.+?)[.!]*$",
    re.IGNORECASE,
)


def _memory_enabled() -> bool:
    try:
        from shield.core.config import load_config

        return bool(load_config().memories.enabled)
    except Exception:  # noqa: BLE001
        return True


def _memory_answer(question: str) -> Optional[FastAnswer]:
    from shield.personal_memory import MemoryRefused, get_store
    from shield.tools.memory_tools import describe

    q = question.strip()
    remember = _REMEMBER_THAT.match(q)
    recall = _RECALL.match(q)
    forget = _FORGET.match(q)
    if not (remember or recall or forget) or not _memory_enabled():
        return None
    store = get_store()

    if remember:
        text = remember.group("text").strip()
        # "remember to call mum" is a reminder, not a memory.
        if text.lower().startswith("to ") or q.endswith("?"):
            return None
        try:
            memory = store.add(
                text, source="you", trusted=True, provenance={"question": q[:500]}
            )
        except MemoryRefused as exc:
            return FastAnswer(str(exc), "memory")
        pin = " I'll keep this in mind in every conversation." if memory.pinned else ""
        return FastAnswer(
            f"Got it, I'll remember: {memory.text} [{memory.ref}].{pin} "
            "You can see or change it on the Memory page.",
            "memory",
            [memory.ref],
        )

    if recall:
        topic = (recall.group("topic") or "").strip()
        if topic and topic.lower() not in {"me", "myself", "us"}:
            found = store.search(topic, limit=8)
        else:
            found = store.list("active", limit=20)
        if not found:
            what = f" about {topic}" if topic else ""
            return FastAnswer(f"I don't have anything remembered{what}.", "memory")
        store.mark_used(found)
        return FastAnswer(
            "Here's what I remember:\n" + "\n".join(f"- {describe(m)}" for m in found),
            "memory",
            [m.ref for m in found],
        )

    what = forget.group("what").strip() if forget else ""
    by_id = re.fullmatch(r"\[?k(\d+)\]?", what, re.IGNORECASE)
    if by_id:
        memory = store.get(int(by_id.group(1)))
        if memory is None:
            return FastAnswer(f"There's no memory {what}.", "memory")
        store.delete(memory.id, source="you")
        return FastAnswer(f"Forgotten: {memory.text}", "memory")
    if what.lower() in {"it", "that", "this", "everything"} or not what:
        return None  # ambiguous: let the agent ask
    matches = store.search(what, limit=5, include_suggested=True)
    if not matches:
        return FastAnswer(f"I don't have anything remembered about {what}.", "memory")
    if len(matches) == 1:
        store.delete(matches[0].id, source="you")
        return FastAnswer(f"Forgotten: {matches[0].text}", "memory")
    listing = "\n".join(f"- {describe(m)}" for m in matches)
    return FastAnswer(
        'Which one should I forget? Say for example "forget '
        f'{matches[0].ref}".\n{listing}',
        "memory",
        [m.ref for m in matches],
    )


# ---------------------------------------------------------------------------
# Notes: "note: ...", "take a note ...", "what did I note about ..."
# ---------------------------------------------------------------------------

_NOTE = re.compile(
    r"^(?:please\s+)?(?:take a note|make a note|add a note|note(?: down)?(?!s)|"
    r"jot(?: down)?|write down)\b\s*(?:that\b|:|,|-)?\s*(?P<text>.+?)\s*$",
    re.IGNORECASE | re.DOTALL,
)
_NOTES_LIST = re.compile(
    r"^(?:(?:show|list|read)(?: me)?|what are)(?: all)? (?:my )?(?:recent |latest |last )?"
    r"notes?(?: (?:about|on|for) (?P<topic>.+?))?\s*\??$"
    r"|^what did i (?:note|write down|jot down)(?: (?:about|on) (?P<topic2>.+?))?\s*\??$",
    re.IGNORECASE,
)


def _notes_answer(question: str) -> Optional[FastAnswer]:
    from shield.notes import NoteRefused, get_store
    from shield.tools.note_tools import describe

    listing = _NOTES_LIST.match(question)
    if listing:
        topic = (listing.group("topic") or listing.group("topic2") or "").strip()
        store = get_store()
        found = store.search(topic, limit=10) if topic else store.list(limit=10)
        if not found:
            about = f" about {topic}" if topic else ""
            return FastAnswer(f"You have no notes{about}.", "notes")
        heading = f"Your notes about {topic}:" if topic else "Your latest notes:"
        return FastAnswer(
            heading + "\n" + "\n".join(f"- {describe(n)}" for n in found),
            "notes",
            [n.ref for n in found],
        )
    match = _NOTE.match(question)
    if not match or question.rstrip().endswith("?"):
        return None
    try:
        note = get_store().add(
            match.group("text"), source="you", provenance={"question": question[:500]}
        )
    except NoteRefused as exc:
        return FastAnswer(str(exc), "notes")
    return FastAnswer(f"Noted [{note.ref}]: {note.text}", "notes", [note.ref])


# ---------------------------------------------------------------------------
# About me: "when is Maya's bus?", "what am I handling today?"
# ---------------------------------------------------------------------------


def _about_change_answer(question: str, today: date) -> Optional[FastAnswer]:
    """"No school on Friday", "Maya's teacher is Ms. Lee", "the bus is on
    time after all", "undo that": a change to about-me.toml, prepared for
    your approval (never from email text). "Cancel that" right after a
    proposal just cancels it: nothing was written, so nothing to approve."""
    try:
        from shield.actions import context
        from shield.ontology import changes
        from shield.ontology.live import refresh
        from shield.ontology.store import get_store

        turn = context.current_turn()
        if turn is not None and turn.read_email:
            return None
        if changes.is_undo_last(question):
            cancelled = _cancel_latest_pending()
            if cancelled is not None:
                return cancelled
            change = changes.undo_last()
            if change is None:
                return None
        else:
            refresh()
            change = changes.parse(question, today, get_store())
            if change is None:
                return None
        if not change.block and not change.remove:
            return FastAnswer(change.reply, "about")
        if change.block:
            errors = changes.check(change.block, today)
            if errors:
                return FastAnswer(f"I couldn't add that to about-me.toml: {errors[0]}", "about")
        from shield.actions.store import get_store as actions
        from shield.tools.action_tools import _notify, _provenance_warnings

        warnings, provenance = _provenance_warnings()
        # Saying a fact is how you ask for this; that warning would be noise.
        warnings = [w for w in warnings if "didn't ask for an action" not in w]
        payload = {"description": change.description}
        payload.update({"remove": change.remove} if change.remove else {"block": change.block})
        before = {a.id for a in actions().list(["pending"], limit=200)}
        action = actions().propose(changes.KIND, payload, change.description, warnings=warnings, provenance=provenance)
        if action.id not in before:
            _notify(change.description)
    except Exception:  # noqa: BLE001 - never break answering
        return None
    verb = "take this out of" if change.remove else "add this to"
    what = change.description.removeprefix("Remove ") if change.remove else change.description
    return FastAnswer(
        f"I'll {verb} about-me.toml once you approve it: {what}. "
        f"Approve it from the bell (or: shield actions approve {action.id}).",
        "about",
        [action.id],
    )


_CANCEL_WITHIN = timedelta(minutes=15)


def _cancel_latest_pending() -> Optional[FastAnswer]:
    """Cancel the newest proposal still waiting, if it's from the last few
    minutes (cancelling never changes anything outside SHIELD)."""
    from shield.actions.store import get_store as actions

    pending = actions().list(["pending"], limit=50)
    if not pending:
        return None
    latest = max(pending, key=lambda a: a.created_at)
    try:
        created = datetime.fromisoformat(latest.created_at)
    except ValueError:
        return None
    if datetime.now(created.tzinfo) - created > _CANCEL_WITHIN:
        return None
    actions().cancel(latest.id)
    return FastAnswer(f"Cancelled: {latest.summary}. Nothing was changed.", "about", [latest.id])


def _about_answer(question: str, today: date) -> Optional[FastAnswer]:
    try:
        from shield.ontology import sources
        from shield.ontology.answers import answer as about
        from shield.ontology.store import citing

        with citing() as used:
            found = about(question, today)
        if found is not None:
            sources.remember(question, used)  # for "where did you get that?"
    except Exception:  # noqa: BLE001 - the about-me store must never break answering
        return None
    return FastAnswer(found.text, "about") if found is not None else None


def _records_answer(question: str, today: date) -> Optional[FastAnswer]:
    """Passports, visas, I-94, licenses: expiry dates, what's due, whether a
    trip works. Names and dates only; never a document number."""
    try:
        from shield.records.answers import answer as records

        found = records(question, today)
    except Exception:  # noqa: BLE001 - records must never break answering
        return None
    return FastAnswer(found.text, "records") if found is not None else None


def _area_answer(question: str, today: date) -> Optional[FastAnswer]:
    """"What's going on with school this week?": one life area's special
    days, responsibilities, linked events and recent mail."""
    try:
        from shield.ontology.areas import answer as area

        text = area(question, today)
    except Exception:  # noqa: BLE001 - never break answering
        return None
    return FastAnswer(text, "about") if text else None


def _sources_answer(question: str) -> Optional[FastAnswer]:
    """"Where did you get that?": the lines in about-me.toml behind the last
    answer from it, and who wrote each one."""
    try:
        from shield.ontology import sources

        if not sources.is_ask(question):
            return None
        return FastAnswer(sources.answer(), "about")
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# Lists: "what do I need to buy from Costco?", "add milk to Trader Joe's"
# ---------------------------------------------------------------------------


def _lists_answer(question: str) -> Optional[FastAnswer]:
    """Shopping lists, read and changed at once (they are SHIELD's own data,
    so no approval is needed; nothing outside SHIELD changes)."""
    try:
        from shield.actions import context
        from shield.lists.commands import handle

        turn = context.current_turn()
        if turn is not None and turn.read_email:
            return None  # never act on words that came from an email
        reply = handle(question)
    except Exception:  # noqa: BLE001 - lists must never break answering
        return None
    if reply is None:
        return None
    return FastAnswer(reply.text, "error" if reply.kind == "error" else "lists", reply.refs)


# ---------------------------------------------------------------------------
# Calendar events: "add dentist on Friday at 3pm" (prepared for approval)
# ---------------------------------------------------------------------------


def _event_answer(question: str, now: Optional[datetime]) -> Optional[FastAnswer]:
    """Prepare a clearly stated event at once; it still waits for approval."""
    from shield.actions import context
    from shield.agents.event_parse import parse

    turn = context.current_turn()
    if turn is not None and turn.read_email:
        return None  # never act on words that came from an email
    if now is None:
        from shield.tools.personal_data import _tz

        now = datetime.now(_tz())
    parsed = parse(question, now)
    if parsed is None:
        return None
    from shield.tools.action_tools import ProposeCalendarEventTool

    args = {"title": parsed.title, "all_day": parsed.all_day}
    if parsed.all_day:
        args["start"] = parsed.start.date().isoformat()
    else:
        args["start"] = parsed.start.strftime("%Y-%m-%dT%H:%M")
        if parsed.end is not None:
            args["end"] = parsed.end.strftime("%Y-%m-%dT%H:%M")
    if parsed.location:
        args["location"] = parsed.location
    if parsed.calendar:
        args["calendar"] = parsed.calendar
    result = ProposeCalendarEventTool().execute(**args)
    if not result.success:
        return FastAnswer(result.content, "error")
    action_id = result.metadata.get("action_id", "")
    from shield.actions.store import get_store

    action = get_store().get(action_id) if action_id else None
    what = action.summary if action is not None else f"Add '{parsed.title}'"
    where = f" at {parsed.location}" if parsed.location else ""
    return FastAnswer(
        f"Ready for your approval: {what}{where}. Approve it from the bell "
        f"(or: shield actions approve {action_id}).",
        "calendar_proposal",
        [action_id] if action_id else [],
    )


# ---------------------------------------------------------------------------
# Reminders: "remind me to call mum tomorrow at 6pm"
# ---------------------------------------------------------------------------


def _reminder_answer(question: str, now: Optional[datetime]) -> Optional[FastAnswer]:
    from shield.agents.reminder_parse import parse

    if not re.match(
        r"^(?:hey\s+\w+[,\s]+)?(?:please\s+|can you\s+|could you\s+)?"
        r"(?:remind me|set a reminder|add a reminder|create a reminder)\b",
        question.strip(),
        re.IGNORECASE,
    ):
        return None
    if now is None:
        from shield.tools.personal_data import _tz

        now = datetime.now(_tz())
    parsed = parse(question, now)
    if parsed is None:
        return None  # unclear: let the assistant ask
    from shield.tools.action_tools import ProposeReminderTool

    result = ProposeReminderTool().execute(
        title=parsed.title, due=parsed.due.isoformat() if parsed.due else ""
    )
    if not result.success:
        return FastAnswer(result.content, "error")
    when = (
        f" for {parsed.due.strftime('%a %b')} {parsed.due.day}, "
        f"{parsed.due.strftime('%I:%M %p').lstrip('0')}"
        if parsed.due
        else ""
    )
    action_id = result.metadata.get("action_id", "")
    done = _auto_approve_reminder(action_id)
    if done is not None:
        return FastAnswer(done, "reminder", [action_id])
    return FastAnswer(
        f"Reminder \u201c{parsed.title}\u201d{when} is ready. Approve it from the bell "
        f"(or: shield actions approve {action_id}).",
        "reminder",
        [action_id],
    )


def _auto_approve_reminder(action_id: str) -> Optional[str]:
    """Carry out a reminder straight away when the user opted in.

    Only for reminders the user asked for in this message, with no email
    read in the same turn. Returns the outcome text, or None to leave the
    reminder waiting for approval.
    """
    from shield.actions import context

    try:
        from shield.core.config import load_config

        if not load_config().actions.auto_approve_reminders:
            return None
    except Exception:  # noqa: BLE001
        return None
    turn = context.current_turn()
    if not action_id or turn is None or turn.read_email or not turn.asked_for_action:
        return None
    from shield.actions.execute import execute
    from shield.actions.store import ActionError, get_store

    store = get_store()
    action = store.get(action_id)
    if action is None or action.kind != "reminder_create" or action.warnings:
        return None
    try:
        finished = store.approve(
            action.id,
            action.payload_hash,
            execute,
            actor="you (auto-approve reminders)",
        )
    except ActionError:
        return None
    return finished.result or finished.error


#: Requests to do something (Phase 5 actions) are left to the agent.
_ACTION_COMMAND = re.compile(
    r"^(?:hey\s+\w+[,\s]+)?(?:please\s+|can you\s+|could you\s+|would you\s+|"
    r"will you\s+|i want you to\s+|i need you to\s+|help me\s+|go ahead and\s+)?"
    r"(?:send|reply|respond|draft|write\s+(?:to|back|an?\s+(?:e-?mail|message|reply)|the\s+(?:e-?mail|reply|message))|"
    r"compose|forward|schedule|book|add|create|"
    r"put|set up|invite|remind|move|reschedule|change|update|rename|cancel|"
    r"postpone|email|mail)\b"
)


def answer(
    question: str,
    *,
    today: date,
    summarize: Optional[Callable[[Any], Optional[str]]] = None,
    now: Optional[datetime] = None,
) -> Optional[FastAnswer]:
    """A direct answer for a recognised question, or None to use the agent."""
    q = (question or "").strip()
    if not q or len(q) > 300:
        return None
    lowered = q.lower()
    from shield.agents.smalltalk import reply as smalltalk

    chat = smalltalk(q)
    if chat is not None:
        return FastAnswer(chat, "chat")
    cited = _sources_answer(q)
    if cited is not None:
        return cited
    change = _about_change_answer(q, today)
    if change is not None:
        return change
    remembered = _memory_answer(q)
    if remembered is not None:
        return remembered
    noted = _notes_answer(q)
    if noted is not None:
        return noted
    try:
        from shield.chief.i485 import answer as green_card

        filing = green_card(q, today)
    except Exception:  # noqa: BLE001 - never break answering
        filing = None
    if filing is not None:
        return FastAnswer(filing, "chief")
    try:
        from shield.chief.answers import answer as official_news

        news = official_news(q)
    except Exception:  # noqa: BLE001 - never break answering
        news = None
    if news is not None:
        return FastAnswer(news, "chief")
    records = _records_answer(q, today)
    if records is not None:
        return records
    try:
        from shield.planning.answers import answer as plans

        planned = plans(q, today)
    except Exception:  # noqa: BLE001 - never break answering
        planned = None
    if planned is not None:
        return FastAnswer(planned, "plans")
    area = _area_answer(q, today)
    if area is not None:
        return area
    about = _about_answer(q, today)
    if about is not None:
        return about
    reminder = _reminder_answer(q, now)
    if reminder is not None:
        return reminder
    listed = _lists_answer(q)
    if listed is not None:
        return listed
    event = _event_answer(q, now)
    if event is not None:
        return event
    from shield.agents.quick_math import solve

    arithmetic = solve(q)
    if arithmetic is not None:
        return FastAnswer(arithmetic, "math")
    if _ACTION_COMMAND.search(lowered):
        return None  # "send/schedule/remind ..." needs the agent to propose it
    try:
        from shield.agents import weather_plans

        if weather_plans.wants_weather(q) and not _MAIL_WORDS.search(lowered):
            return weather_plans.answer(q, today, FastAnswer)
        if _MAIL_WORDS.search(lowered) or _SENT_ASK.search(lowered):
            return _mail_answer(q, summarize, now)
        if re.search(r"\b(birthdays?|bday|anniversar(y|ies)|born)\b", lowered):
            return _special_answer(q)
        if _CALENDAR_WORDS.search(lowered):
            span = date_range(q, today)
            if span:
                return _calendar_answer(*span, today=today)
    except PermissionError as exc:
        return FastAnswer(str(exc), "error")
    except RuntimeError as exc:
        return FastAnswer(f"I couldn't read your data: {exc}", "error")
    return None
