# ruff: noqa: E501
"""Where an answer came from: "Where did you get that?"

Every entry in the about-me store knows its line in about-me.toml and who
wrote it (you, or Sam with your approval). An answer from the store keeps
the entries it used for a while, so you can ask straight after it. All of
it stays in memory on this Mac.
"""

from __future__ import annotations

import re
import threading
import time
from datetime import date
from typing import Iterable, List, Tuple

KEEP_SECONDS = 30 * 60

_ASK = re.compile(
    r"^(?:(?:hey|ok|okay)\s+)?(?:sam(?:antha)?[,:]?\s+)?"
    r"(?:where did (?:you|that|this) (?:get|find|read|hear|come)(?: (?:that|this|it))?(?: from)?|"
    r"how do you know(?: (?:that|this|it))?|what(?:'s| is| are) (?:your|the) sources?|"
    r"where(?:'s| is| does) (?:that|this) (?:from|come from)|sources?|says who|according to what)"
    r"\s*[?.!]*$",
    re.I,
)

_LOCK = threading.Lock()
_last: Tuple[float, str, list] = (0.0, "", [])


def is_ask(text: str) -> bool:
    return bool(_ASK.match((text or "").strip()))


def remember(question: str, items: Iterable) -> None:
    global _last
    items = [i for i in items if getattr(i, "line", 0)]
    if items:
        with _LOCK:
            _last = (time.monotonic(), question, items)


def forget() -> None:
    global _last
    with _LOCK:
        _last = (0.0, "", [])


def _by(by: str) -> str:
    if by.startswith("sam:"):
        try:
            day = date.fromisoformat(by[4:])
            return f"added by Sam on {day.strftime('%a %b')} {day.day}, you approved it"
        except ValueError:
            return "added by Sam, you approved it"
    return "you wrote it"


def _what(item) -> str:  # noqa: ANN001
    if hasattr(item, "attribute"):  # a Fact
        attribute = item.attribute.replace("_", " ")
        if item.valid_from:
            from shield.ontology.changes import _when_words

            first = date.fromisoformat(item.valid_from)
            last = date.fromisoformat(item.valid_to or item.valid_from)
            name = item.value if item.attribute in ("special_day", "no_school") and item.value else attribute
            return f"{name} for {item.entity} {_when_words(first, last)}"
        return f"{item.entity}'s {attribute}" if item.entity else attribute
    if hasattr(item, "title"):  # a Responsibility
        return f"responsibility \"{item.title}\""
    return str(getattr(item, "what", "an entry"))


def lines(items: Iterable) -> List[str]:
    """One line per place in the file: "line 42: Maya's bus dropoff (you wrote it)"."""
    seen: dict = {}
    for item in items:
        line = getattr(item, "line", 0)
        if not line:
            continue
        # A special day's own name says more than the times it moves.
        better = hasattr(item, "attribute") and item.attribute in ("special_day", "no_school")
        if line not in seen or better:
            seen[line] = item
    return [f"line {n}: {_what(seen[n])} ({_by(seen[n].by)})" for n in sorted(seen)]


def answer() -> str:
    """The reply to "where did you get that?"."""
    with _LOCK:
        when, question, items = _last
    if not items or time.monotonic() - when > KEEP_SECONDS:
        return ("I haven't answered anything from about-me.toml in the last half hour. "
                "Ask your question again, then ask where it came from.")
    found = lines(items)
    asked = question.strip().rstrip("?")
    head = f"My answer to \u201c{asked}?\u201d came from about-me.toml:" if asked else "That came from about-me.toml:"
    return head + "\n" + "\n".join(f"- {line}" for line in found)
