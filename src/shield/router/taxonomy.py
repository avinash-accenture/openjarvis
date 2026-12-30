# ruff: noqa: E501
"""The taxonomy: every kind of request SHIELD recognises, declared once.

Each intent says which domain it belongs to, which tier handles it, and
whether it changes anything (and so whether you approve it first):

* tier 0: plain code on this Mac, no model at all;
* tier 1: one narrow local-model call with a checked answer format
  (planned: Phase 3);
* tier 2: the full local assistant (Ollama), for anything not recognised.

The names match the classes in ``schema.ttl`` so the same words describe a
request when it is routed and the data it is about.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple


@dataclass(frozen=True)
class Intent:
    name: str
    domain: str
    tier: int
    description: str
    writes: bool = False  # changes SHIELD's own data (lists, notes, memory)
    approval: bool = False  # changes something outside SHIELD: you approve it
    network: str = ""  # an allowed destination it uses ("weather"), if any


_ALL: Tuple[Intent, ...] = (
    Intent("memory.remember", "memory", 0, "Remember a fact you state", writes=True),
    Intent("memory.recall", "memory", 0, "What SHIELD remembers"),
    Intent("memory.forget", "memory", 0, "Forget a remembered fact", writes=True),
    Intent("note.create", "notes", 0, "Take a note", writes=True),
    Intent("note.search", "notes", 0, "Show or search your notes"),
    Intent("about.fact", "about", 0, "A fact about someone: bus, school, job, birthday"),
    Intent("about.person", "about", 0, "Who someone is and how they're connected"),
    Intent("about.today", "about", 0, "Your responsibilities due today"),
    Intent("about.area", "about", 0, "One life area: school, activities, health... (special days, duties, events, mail)"),
    Intent("about.source", "about", 0, "Where the last about-me answer came from: lines and who wrote them"),
    Intent("about.change", "about", 0, "Add to or undo in about-me.toml: a special day or a fact (you approve it)", approval=True),
    Intent("chief.news", "chief", 0, "Official immigration and travel news that matches your documents"),
    Intent("chief.i485", "chief", 0, "Green card filing: priority date vs the Visa Bulletin, and the I-485 document checklist"),
    Intent("chief.ask", "chief", 2, "Immigration and travel questions: official sources, looked up with nothing personal sent"),
    Intent("plans.ask", "plans", 0, "School breaks, trip ideas from the travel wishlist, flight prices and when to book"),
    Intent("records.expiry", "records", 0, "When a document expires: passport, visa, I-94, license (never its number)"),
    Intent("records.due", "records", 0, "Documents expiring in the next months"),
    Intent("records.trip", "records", 0, "Whether documents on file allow a trip (6-month passport rule, visas, I-94)"),
    Intent("records.windows", "records", 0, "Until when each person can travel abroad on the documents on file"),
    Intent("records.list", "records", 0, "Which documents are on file (names and dates only)"),
    Intent("records.number", "records", 0, "A document number: refused, with how to see it on the Mac"),
    Intent("reminder.create", "reminders", 0, "Prepare a reminder", approval=True),
    Intent("lists.show", "lists", 0, "What's on a shopping list"),
    Intent("lists.add", "lists", 0, "Add items to a list", writes=True),
    Intent("lists.tick", "lists", 0, "Tick off or remove items", writes=True),
    Intent("lists.clear", "lists", 0, "Clear a list", writes=True),
    Intent("lists.error", "lists", 0, "A list command SHIELD refused"),
    Intent("calendar.create", "calendar", 0, "Prepare a clearly stated event", approval=True),
    Intent("calendar.query", "calendar", 0, "Events on a day or in a range"),
    Intent("calendar.special", "calendar", 0, "Birthdays and anniversaries"),
    Intent("mail.important", "mail", 0, "Email that needs attention"),
    Intent("mail.sent", "mail", 0, "Email you sent"),
    Intent("mail.account_latest", "mail", 0, "Latest email in one account"),
    Intent("mail.latest_from", "mail", 0, "Latest email from someone"),
    Intent("mail.unread", "mail", 0, "Unread email"),
    Intent("mail.from", "mail", 0, "Recent email from someone (about-me links: \"Maya's school\")"),
    Intent("mail.about", "mail", 0, "Email about a topic"),
    Intent("weather.day", "weather", 0, "Forecast and its effect on plans", network="weather"),
    Intent("math", "general", 0, "Arithmetic"),
    Intent("general.smalltalk", "general", 0, "Thanks, praise, hello, goodbye: an instant reply"),
    Intent("action.request", "actions", 2, "Send, reply, schedule: the assistant prepares it", approval=True),
    Intent("personal.ask", "personal", 2, "A question about your data the router doesn't know yet"),
    Intent("general.chat", "general", 2, "Anything else (no personal data needed)"),
)

INTENTS: Dict[str, Intent] = {intent.name: intent for intent in _ALL}

#: The fast path's own labels, mapped to intents (for the trace).
FAST_PATH_LABELS: Dict[str, str] = {
    "memory": "memory",
    "notes": "notes",
    "about": "about",
    "records": "records",
    "plans": "plans",
    "chief": "chief",
    "reminder": "reminders",
    "lists": "lists",
    "calendar_proposal": "calendar",
    "math": "general",
    "chat": "general",
    "weather": "weather",
    "mail": "mail",
    "calendar": "calendar",
    "special": "calendar",
    "error": "",
}


def domains() -> Dict[str, Tuple[Intent, ...]]:
    grouped: Dict[str, list] = {}
    for intent in _ALL:
        grouped.setdefault(intent.domain, []).append(intent)
    return {k: tuple(v) for k, v in grouped.items()}
