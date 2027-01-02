# ruff: noqa: E501
"""Route a request to an intent without carrying it out.

``classify`` asks the same questions as the fast path, in the same order,
using the same patterns and parsers, but changes nothing: no list is
edited, no note taken, no event proposed, no mail or calendar read. That
makes it safe to call for every request (the trace), for ``shield router
explain``, and in tests.

List commands depend on what's on your lists ("got the milk" ticks milk
only if it's there), so they are tried against a throw-away copy of the
lists database.
"""

from __future__ import annotations

import re
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Optional

from shield.router.taxonomy import INTENTS, Intent


@dataclass
class Route:
    intent: str
    slots: Dict[str, Any] = field(default_factory=dict)
    reason: str = ""

    @property
    def info(self) -> Intent:
        return INTENTS[self.intent]

    @property
    def tier(self) -> int:
        return self.info.tier

    @property
    def domain(self) -> str:
        return self.info.domain


def _now() -> datetime:
    from shield.tools.personal_data import _tz

    return datetime.now(_tz())


def _strip_address(text: str) -> str:
    try:
        from shield.agents.addressing import assistant_names, strip_address

        return strip_address(text, assistant_names())
    except Exception:  # noqa: BLE001
        return text


# ---------------------------------------------------------------------------
# Lists, tried on a copy
# ---------------------------------------------------------------------------

_scratch_lock = threading.Lock()
_scratch_dir: Optional[tempfile.TemporaryDirectory] = None


def _list_kind(question: str) -> Optional[str]:
    from shield.lists import names
    from shield.lists.commands import handle
    from shield.lists.store import ListsStore

    if not getattr(names.settings(), "enabled", True):
        return None
    global _scratch_dir
    with _scratch_lock:
        if _scratch_dir is None:
            _scratch_dir = tempfile.TemporaryDirectory(prefix="shield-route-")
        from shield.lists import get_store

        real = get_store()
        path = Path(_scratch_dir.name) / "lists.db"
        scratch = ListsStore(path)
        try:
            with real._lock:
                real._conn.backup(scratch._conn)
            reply = handle(question, store=scratch)
        finally:
            scratch.close()
            path.unlink(missing_ok=True)
    if reply is None:
        return None
    return {"show": "lists.show", "add": "lists.add", "tick": "lists.tick",
            "clear": "lists.clear"}.get(reply.kind, "lists.error")


# ---------------------------------------------------------------------------
# The order of the fast path
# ---------------------------------------------------------------------------


def _memory(q: str) -> Optional[Route]:
    from shield.agents import fast_path as fp

    if not fp._memory_enabled():
        return None
    remember, recall, forget = fp._REMEMBER_THAT.match(q), fp._RECALL.match(q), fp._FORGET.match(q)
    if remember:
        text = remember.group("text").strip()
        if text.lower().startswith("to ") or q.endswith("?"):
            return None
        return Route("memory.remember", {"text": text})
    if recall:
        return Route("memory.recall", {"topic": (recall.group("topic") or "").strip()})
    if forget:
        what = forget.group("what").strip()
        if what.lower() in {"it", "that", "this", "everything"} or not what:
            return None
        return Route("memory.forget", {"what": what})
    return None


def _notes(q: str) -> Optional[Route]:
    from shield.agents import fast_path as fp

    listing = fp._NOTES_LIST.match(q)
    if listing:
        topic = (listing.group("topic") or listing.group("topic2") or "").strip()
        return Route("note.search", {"topic": topic})
    match = fp._NOTE.match(q)
    if match and not q.rstrip().endswith("?"):
        return Route("note.create", {"text": match.group("text").strip()})
    return None


_REMINDER_LEAD = re.compile(
    r"^(?:hey\s+\w+[,\s]+)?(?:please\s+|can you\s+|could you\s+)?"
    r"(?:remind me|set a reminder|add a reminder|create a reminder)\b",
    re.IGNORECASE,
)


def _reminder(q: str, now: datetime) -> Optional[Route]:
    from shield.agents.reminder_parse import parse

    if not _REMINDER_LEAD.match(q.strip()):
        return None
    parsed = parse(q, now)
    if parsed is None:
        return None
    return Route(
        "reminder.create",
        {"title": parsed.title, "due": parsed.due.isoformat() if parsed.due else ""},
    )


def _event(q: str, now: datetime) -> Optional[Route]:
    from shield.agents.event_parse import parse

    parsed = parse(q, now)
    if parsed is None:
        return None
    slots = {"title": parsed.title, "start": parsed.start.isoformat(), "all_day": parsed.all_day}
    if parsed.location:
        slots["location"] = parsed.location
    if parsed.calendar:
        slots["calendar"] = parsed.calendar
    return Route("calendar.create", slots)


def _mail(q: str) -> Optional[Route]:
    from shield.agents import fast_path as fp

    lowered = q.lower().strip()
    if fp._IMPORTANT.search(lowered) and not fp._LATEST.search(lowered):
        return Route("mail.important")
    try:
        account = fp.mentioned_account(q)
    except Exception:  # noqa: BLE001 - no Mail on this machine
        account = None
    if fp._SENT.search(lowered):
        return Route("mail.sent", {"account": account or ""})
    if account and (fp._LATEST_WORD.search(lowered) or lowered.startswith("read")):
        return Route("mail.account_latest", {"account": account})
    match = fp._LATEST.search(lowered)
    if match:
        return Route("mail.latest_from", {"who": match.group("who").strip(" .?'’")})
    match = fp._UNREAD.search(lowered)
    if match:
        return Route("mail.unread", {"who": (match.group("who") or "").strip(" .?'’")})
    match = fp._FROM_ANY.search(lowered)
    if match:
        return Route("mail.from", {"who": match.group("who").strip(" .?'’")})
    match = fp._ABOUT.search(lowered)
    if match and fp._MAIL_WORDS.search(lowered):
        return Route("mail.about", {"topic": match.group("topic").strip(" .?'’")})
    return None


def _about_source(q: str) -> Optional[Route]:
    from shield.ontology.sources import is_ask

    return Route("about.source") if is_ask(q) else None


def _about_change(q: str, today: date) -> Optional[Route]:
    from shield.ontology import changes
    from shield.ontology.store import get_store

    if changes.is_undo_last(q):
        return Route("about.change", {}, "undo or cancel the last change")
    found = changes.parse(q, today, get_store())  # reads only; nothing is proposed
    return Route("about.change") if found is not None else None


def _about_area(q: str, today: date) -> Optional[Route]:
    from shield.ontology.areas import parse
    from shield.ontology.store import get_store

    found = parse(q, today, get_store())
    return Route("about.area", {"area": found[0]}) if found else None


def _i485_ask(q: str, today: date) -> bool:
    from shield.chief import i485

    t = (q or "").strip()
    return bool(t) and len(t) <= 250 and not i485._ELSEWHERE.search(t) and bool(i485._TOPIC.search(t)) and bool(
        i485._DOCS.search(t) or i485._WHEN.search(t) or i485._HISTORY.search(t))


def _immigration(q: str) -> bool:
    from shield.chief.vocab import is_immigration

    return is_immigration(q)


def _news_ask(q: str) -> bool:
    from shield.chief.answers import _ELSEWHERE, NEWS_ASK

    return bool(NEWS_ASK.search(q)) and not _ELSEWHERE.search(q)


def _records(q: str, today: date) -> Optional[Route]:
    from shield.records.answers import intents, parse

    found = parse(q, today)  # reads only
    return Route(intents()[found.kind]) if found is not None else None


def _plans(q: str, today: date) -> bool:
    from shield.planning.answers import answer

    return answer(q, today, act=False) is not None  # reads the school calendar and stored prices only; never mail


def _about(q: str, today: date) -> Optional[Route]:
    from shield.ontology.answers import answer

    found = answer(q, today)  # read-only lookups
    return Route(found.intent) if found is not None else None


def _model_route(q: str, reason: str) -> Route:
    """Tier 2: does it need your data (main model) or not (quick model)?"""
    try:
        from shield.agents.personal import (
            _ACTION_TOOLS,
            _CALENDAR_TOOLS,
            _MAIL_TOOLS,
            _MEMORY_TOOLS,
            relevant_tool_names,
        )
        from shield.security.tool_policy import DEFAULT_ALLOWED_TOOLS

        personal = _MAIL_TOOLS | _CALENDAR_TOOLS | _ACTION_TOOLS | _MEMORY_TOOLS
        personal |= {"take_note", "search_notes"}
        tools = relevant_tool_names(q, set(DEFAULT_ALLOWED_TOOLS)) & personal
    except Exception:  # noqa: BLE001
        tools = {"?"}
    if tools:
        return Route("personal.ask", {"tools": sorted(tools)}, reason)
    return Route("general.chat", {}, reason)


def classify(
    question: str,
    *,
    now: Optional[datetime] = None,
    today: Optional[date] = None,
) -> Route:
    """The intent for *question*, decided without side effects."""
    from shield.agents import fast_path as fp

    q = _strip_address((question or "").strip()).strip()
    if not q:
        return Route("general.chat", {}, "empty")
    if len(q) > 300:
        return _model_route(q, "longer than the fast path handles")
    now = now or _now()
    today = today or now.date()
    lowered = q.lower()

    from shield.agents.smalltalk import reply as smalltalk

    steps = (
        lambda: Route("general.smalltalk") if smalltalk(q) is not None else None,
        lambda: _safe(_about_source, q),
        lambda: _safe(_about_change, q, today),
        lambda: _memory(q),
        lambda: _notes(q),
        lambda: Route("chief.i485") if _safe(_i485_ask, q, today) else None,
        lambda: Route("chief.news") if _safe(_news_ask, q) else None,
        lambda: _safe(_records, q, today),
        lambda: Route("plans.ask") if _safe(_plans, q, today) else None,
        lambda: _safe(_about_area, q, today),
        lambda: _safe(_about, q, today),
        lambda: _reminder(q, now),
        lambda: (lambda k: Route(k) if k else None)(_safe(_list_kind, q)),
        lambda: _event(q, now),
        lambda: Route("chief.ask", {}, "immigration or travel rules") if _safe(_immigration, q) else None,
    )
    for step in steps:
        route = step()
        if route is not None:
            return route

    from shield.agents.quick_math import solve

    if solve(q) is not None:
        return Route("math")
    if fp._ACTION_COMMAND.search(lowered):
        return Route("action.request", {}, "asks to send, schedule or change something")
    from shield.agents import weather_plans

    if weather_plans.wants_weather(q) and not fp._MAIL_WORDS.search(lowered):
        return Route("weather.day")
    if fp._MAIL_WORDS.search(lowered) or fp._SENT_ASK.search(lowered):
        return _mail(q) or _model_route(q, "mail question the fast path doesn't know")
    if re.search(r"\b(birthdays?|bday|anniversar(y|ies)|born)\b", lowered):
        return Route("calendar.special")
    if fp._CALENDAR_WORDS.search(lowered):
        span = fp.date_range(q, today)
        if span:
            return Route(
                "calendar.query",
                {"start": span[0].isoformat(), "end": span[1].isoformat(), "label": span[2]},
            )
    return _model_route(q, "no intent matched")


def _safe(fn, *args):  # noqa: ANN001, ANN202
    try:
        return fn(*args)
    except Exception:  # noqa: BLE001 - routing must never break answering
        return None
