# ruff: noqa: E501
"""Curated rules and their check against the official pages they cite.

A rule is *verified* when every anchor (exact wording copied from its
source) is still on the latest copy of that page. If a page changes and
some wording is gone, the rule is marked *changed*: answers that use it say
it may be out of date until it's reviewed. A rule never checked yet is
*unverified*.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import tomllib

_HERE = Path(__file__).parent


@dataclass
class Rule:
    id: str
    title: str
    short: str
    jurisdiction: str
    conditions: List[str]
    advice: str
    citations: List[Dict[str, Any]]
    params: Dict[str, Any] = field(default_factory=dict)


def sources() -> Dict[str, Dict[str, Any]]:
    data = tomllib.loads((_HERE / "sources.toml").read_text(encoding="utf-8"))
    return {s["id"]: s for s in data["source"]}


def load(rules_dir: Optional[Path] = None) -> Dict[str, Rule]:
    out: Dict[str, Rule] = {}
    for path in sorted((rules_dir or _HERE / "rules").glob("*.toml")):
        d = tomllib.loads(path.read_text(encoding="utf-8"))
        known = {"id", "title", "short", "jurisdiction", "conditions", "advice", "citations"}
        out[d["id"]] = Rule(d["id"], d["title"], d.get("short", ""), d.get("jurisdiction", ""), list(d.get("conditions", [])),
                            d.get("advice", ""), list(d.get("citations", [])), {k: v for k, v in d.items() if k not in known})
    return out


def get(rule_id: str) -> Rule:
    return load()[rule_id]


def matching(question: str) -> List[Rule]:
    """Rules the question is about: it names every topic in one of the rule's
    ``match`` groups (e.g. H-4 + employment authorization)."""
    from shield.chief import vocab

    asked = {t.name.casefold() for t in vocab.topics(question)}
    return [r for r in load().values()
            if any(group and all(str(t).casefold() in asked for t in group) for group in r.params.get("match", []))
            and not any(str(t).casefold() in asked for t in r.params.get("exclude", []))]


def describe(rule: Rule) -> str:
    """The rule in plain words, with its citation and how far to trust it."""
    cites = ", ".join(sorted({sources()[c["source"]]["title"].split(":")[0] for c in rule.citations if c["source"] in sources()}))
    return (f"{rule.title} ({cites}): " + "; ".join(rule.conditions) + f". {rule.advice} {status_line(rule.id)}")


def normalise(text: str) -> str:
    """For comparing wording: one case, straight quotes and dashes, single spaces."""
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    text = re.sub(r"[\u2010-\u2015]", "-", text)
    return re.sub(r"\s+", " ", text).strip().casefold()


def check(rule: Rule, texts: Dict[str, Optional[str]]) -> Dict[str, Any]:
    """{status, missing}: *texts* maps source id -> latest page text (None: never read)."""
    missing: List[str] = []
    unread: List[str] = []
    for citation in rule.citations:
        text = texts.get(citation["source"])
        if text is None:
            unread.append(citation["source"])
            continue
        page = normalise(text)
        missing += [a for a in citation.get("anchors", []) if normalise(a) not in page]
    if unread and not missing:
        return {"status": "unverified", "missing": [], "unread": unread}
    return {"status": "changed" if missing else "verified", "missing": missing, "unread": unread}


def status(rule_id: str) -> Dict[str, Any]:
    """The rule's last check on this Mac: {status, checked_at, missing}."""
    try:
        from shield.chief import kb

        if not kb.exists():
            return {"status": "unverified", "checked_at": "", "missing": []}
        found = kb.get_kb().last_check(rule_id)
    except Exception:  # noqa: BLE001 - never break an answer
        found = None
    return found or {"status": "unverified", "checked_at": "", "missing": []}


def status_line(rule_id: str) -> str:
    """For answers: how far to trust the rule right now."""
    st = status(rule_id)
    rule = load().get(rule_id)
    src = sources()
    where = ", ".join(sorted({src[c["source"]]["publisher"] for c in rule.citations if c["source"] in src})) if rule else ""
    when = st.get("checked_at", "")[:10]
    if st["status"] == "verified":
        return f"Checked against the official text ({where}) on {when}."
    if st["status"] == "changed":
        return (f"Warning: the official page changed on {when} and some of this rule's wording is gone; "
                "it may be out of date until reviewed (shield chief rules).")
    return f"Not yet checked against the official text on this Mac ({where}): run shield chief refresh."
