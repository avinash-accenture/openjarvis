"""What led to a proposal: the user's question and the tools run before it.

The personal agent opens a turn for each question and records each tool it
runs. Proposal tools read this to warn the user, for example when an email
was read just before the assistant proposed sending something.
"""

from __future__ import annotations

import contextvars
import re
from dataclasses import dataclass, field
from typing import List, Optional

EMAIL_READING_TOOLS = frozenset(
    {"search_email", "read_latest_email", "get_email", "get_email_thread"}
)

#: The user's own message asks for an action (a verb, not just the word
#: "email": "summarise my latest email" is not a request to send one).
ACTION_REQUEST = re.compile(
    r"\b(send|reply|respond|draft|compose|forward|schedule|book|invite|"
    r"remind|reminder|add|create|put|set ?up|move|reschedule|postpone|"
    r"cancel|change|update|rename|write back|write to|"
    r"write (?:an?|the) (?:e-?mail|message|reply|note to|letter to))\b"
    r"|^(?:please\s+|can you\s+|could you\s+|would you\s+)?e-?mail\b"
    r"|\b(?:can|could|would|will) you\s+e-?mail\b",
    re.IGNORECASE,
)


@dataclass
class Turn:
    question: str
    channel: str = "chat"
    tools_used: List[str] = field(default_factory=list)

    @property
    def read_email(self) -> bool:
        return any(name in EMAIL_READING_TOOLS for name in self.tools_used)

    @property
    def asked_for_action(self) -> bool:
        return bool(ACTION_REQUEST.search(self.question or ""))


_current: contextvars.ContextVar[Optional[Turn]] = contextvars.ContextVar(
    "shield_action_turn", default=None
)


def start_turn(question: str, channel: str = "chat") -> contextvars.Token:
    return _current.set(Turn(question=question, channel=channel))


def end_turn(token: contextvars.Token) -> None:
    _current.reset(token)


def current_turn() -> Optional[Turn]:
    return _current.get()


def note_tool(name: str) -> None:
    turn = _current.get()
    if turn is not None:
        turn.tools_used.append(name)
