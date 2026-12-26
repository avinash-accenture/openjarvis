# ruff: noqa: E501
"""What may leave the Mac when the Chief of Staff looks something up.

Privacy by architecture, not by intention:

1. A search query is **built**, never copied: only topic names from the
   immigration vocabulary (``vocab.topics``: "H-1B", "I-94", "automatic
   visa revalidation", "Canada"...). Your words, names, dates and numbers
   are never in it, because nothing but vocabulary entries is put in.
2. The built query is then **checked** by SHIELD's masking (about-me names
   and aliases, record numbers, emails, phones, card numbers, addresses):
   if anything personal is found it isn't sent at all.
3. It goes out only through the network gate, to official hosts, and every
   query and page address sent is **logged** on the Mac
   (``shield chief outbound``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional

from shield.chief import vocab

_SAFE = re.compile(r"^[A-Za-z0-9 .\-§()]+$")
_DIGITS = re.compile(r"\d{5,}")


class Blocked(Exception):
    """The query could carry something personal: it isn't sent."""


@dataclass(frozen=True)
class Query:
    text: str
    topics: List[vocab.Topic]


def build(question: str, max_topics: int = 5) -> Optional[Query]:
    """The search query for *question*, from vocabulary topics only (None: nothing to search for)."""
    picked = [t for t in vocab.topics(question) if t.kind != "agency"][:max_topics]
    if not picked:
        return None
    text = " ".join(t.name for t in picked)
    check(text)
    return Query(text, picked)


def check(text: str) -> None:
    """Raise Blocked if *text* could carry anything personal."""
    if not _SAFE.fullmatch(text or ""):
        raise Blocked("unexpected characters")
    if _DIGITS.search(text):
        raise Blocked("a long number")
    try:
        from shield.lifeios import masking
        from shield.ontology import live

        live.refresh(notify=False)  # the latest about-me names and aliases
        found = masking.leaks(text, masking._store())
    except Exception as exc:  # noqa: BLE001 - can't check: don't send
        raise Blocked(f"masking check failed ({type(exc).__name__})") from exc
    if found:
        raise Blocked("would carry: " + ", ".join(found))


def log(destination: str, sent: str) -> None:
    """Record exactly what left the Mac (the query or the page address)."""
    from shield.chief.kb import get_kb

    get_kb().log_outbound(destination, sent)
