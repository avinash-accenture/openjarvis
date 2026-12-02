# ruff: noqa: E501
"""Calling the assistant by name: "Hey Sam, what's on tomorrow?"

The name is how you get her attention, not part of the question, so it is
taken off before the question is answered. That keeps quick answers (maths,
calendar, mail) working however you start the sentence.
"""

from __future__ import annotations

import re
from typing import Iterable, Tuple

DEFAULT_NAMES: Tuple[str, ...] = ("Sam", "Samantha")
# Whisper sometimes hears "Sam" as one of these.
_SOUNDS_LIKE = ("sammy", "psalm", "salm")
_GREETING = r"(?:(?:hey|hi|hello|ok(?:ay)?|yo|oh)[,!.]?\s+)?"


def assistant_names() -> Tuple[str, ...]:
    """The configured name and aliases (agent.assistant_name / _aliases)."""
    try:
        from shield.core.config import load_config

        agent = load_config().agent
        names = [agent.assistant_name, *str(agent.assistant_aliases or "").split(",")]
    except Exception:  # noqa: BLE001
        return DEFAULT_NAMES
    cleaned = tuple(n.strip() for n in names if n and n.strip())
    return cleaned or DEFAULT_NAMES


def _names_pattern(names: Iterable[str]) -> str:
    words = sorted({n.lower() for n in names} | set(_SOUNDS_LIKE), key=len, reverse=True)
    return "|".join(re.escape(w) for w in words)


def strip_address(text: str, names: Iterable[str] = DEFAULT_NAMES) -> str:
    """The question without "Hey Sam," in front or ", Sam?" at the end."""
    if not text:
        return text
    pattern = _names_pattern(names)
    stripped = re.sub(
        rf"^\s*{_GREETING}(?:{pattern})\b\s*[,.!:;?-]*\s*",
        "",
        text,
        count=1,
        flags=re.IGNORECASE,
    )
    stripped = re.sub(
        rf"[,\s]+(?:{pattern})\s*([?.!]*)\s*$",
        r"\1",
        stripped,
        count=1,
        flags=re.IGNORECASE,
    )
    stripped = stripped.strip()
    if not stripped:
        return text.strip()  # just "Sam?": leave it for a greeting
    return stripped[0].upper() + stripped[1:]
