"""Say each calendar entry once.

The same holiday or birthday often arrives from several calendars (a
holidays subscription, Contacts birthdays, a shared family calendar).
Entries with the same title, on the same day, at the same time (or both all
day) are one thing: they're merged into one, which remembers every calendar
it came from. Same title at different times stays separate (two "Sync"
meetings are two meetings).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

_APOSTROPHE = re.compile(r"['’`]s\b", re.I)


def title_key(title: str) -> str:
    """'New Year’s Eve' == "New Year's eve" == 'New Years Eve'."""
    text = _APOSTROPHE.sub("s", (title or "").casefold())
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def _slot(meta: Dict[str, Any]) -> Tuple[str, str]:
    start = str(meta.get("start") or "")
    day = start[:10]
    if meta.get("all_day"):
        return day, "all day"
    return day, start[11:16] or start


def _richness(doc: Any) -> int:
    meta = doc.metadata or {}
    return sum(
        bool(meta.get(k)) for k in ("location", "notes", "url", "attendees", "about")
    ) + bool(getattr(doc, "content", ""))


def merge_same(docs: List[Any]) -> List[Any]:
    """Documents in, one per (title, day, time); order kept. The kept one is
    the most detailed copy, with metadata['calendars'] listing every source
    calendar and metadata['merged'] how many entries it stands for."""
    groups: Dict[Tuple[str, str, str], List[Any]] = {}
    order: List[Tuple[str, str, str]] = []
    for doc in docs:
        meta = doc.metadata or {}
        key = (title_key(doc.title or ""),) + _slot(meta)
        if not key[0] or not key[1]:
            key = (
                "",
                "",
                str(getattr(doc, "doc_id", id(doc))),
            )  # nothing to compare on: keep as is
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(doc)
    out = []
    for key in order:
        same = groups[key]
        keep = max(same, key=_richness) if len(same) > 1 else same[0]
        if len(same) > 1:
            calendars = []
            for d in same:
                cal = str((d.metadata or {}).get("calendar") or "")
                if cal and cal not in calendars:
                    calendars.append(cal)
            keep.metadata = dict(
                keep.metadata or {}, calendars=calendars, merged=len(same)
            )
        out.append(keep)
    return out
