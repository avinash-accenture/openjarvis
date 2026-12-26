# ruff: noqa: E501
"""Sam: "Any immigration news?", "Any updates on my visa?" from the official
news collected on this Mac (only items that match your documents)."""

from __future__ import annotations

import re
from typing import Optional

_TOPIC = r"(?:immigration|visas?|uscis|h-?1b|h-?4|ead|work permit|green cards?|i-?94|travel rules?|official|federal register|cbp|dhs)"
_NEWS = r"(?:news|updates?|changes|changed|announcements?|anything new|what's new|whats new)"
NEWS_ASK = re.compile(rf"\b{_NEWS}\b.*\b{_TOPIC}\b|\b{_TOPIC}\b.*\b{_NEWS}\b", re.I)
_ELSEWHERE = re.compile(r"\b(?:e-?mails?|inbox|messages?|calendar|remind|note)\b", re.I)


def answer(question: str, limit: int = 5) -> Optional[str]:
    q = (question or "").strip()
    if not q or len(q) > 200 or not NEWS_ASK.search(q) or _ELSEWHERE.search(q):
        return None
    from shield.chief import kb

    if not kb.exists():
        return "I haven't read the official sources on this Mac yet. Run: shield chief refresh"
    items = kb.get_kb().news(limit=limit, matched_only=True)
    if not items:
        return ("No official updates matching your documents so far (USCIS news and the Federal Register, "
                "checked daily). Full list: shield chief news --all")
    lines = ["Latest official updates that match your documents:"]
    for n in items:
        lines.append(f"- {n['published'][:10]}: {n['title']} ({', '.join(n['matched'][:3])})")
    lines.append("Links: shield chief news")
    return "\n".join(lines)
