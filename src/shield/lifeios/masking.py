# ruff: noqa: E501
"""Reversible masking: private details out before a cloud call, back in after.

    masked = mask("Maya's card 4111 1111 1111 1111 ...")
    # masked.text   -> "[person 1]'s card [card 1] ..."
    # masked.map_id -> "m_3f9a..."  (the token map stays on this Mac)
    reply = <cloud model>(masked.text)
    unmask(reply, masked.map_id).text   # names and numbers back

What is masked:

- names and labelled values from about-me (people, places, schools,
  addresses, health details...), with the same sensitivity labels the lock
  screen uses (``ontology/labels.py``);
- fixed patterns, whatever about-me says: email addresses, phone numbers,
  card numbers (Luhn-checked), US social security numbers, IBANs, account
  and routing numbers, and other long numbers.

The same value gets the same placeholder for as long as the map lives, so
several calls can share one map (pass ``map_id`` again). Maps are kept in
``$SHIELD_HOME/lifeios/masks.db`` (mode 600) and deleted after
``KEEP_DAYS``; the API never returns a map's contents.

If a label says a detail must never leave (``cloud = "never"``), the text is
``blocked``: nothing masked is returned and the caller must not send it.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

KEEP_DAYS = 7


def _luhn(digits: str) -> bool:
    total, parity = 0, len(digits) % 2
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _card(m: re.Match) -> bool:
    digits = re.sub(r"\D", "", m.group(0))
    return 13 <= len(digits) <= 19 and _luhn(digits)


# (kind, pattern, check). Order matters: earlier kinds win an overlap.
_PATTERNS: List[Tuple[str, re.Pattern, object]] = [
    ("email", re.compile(r"(?<![\w.+-])[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"), None),
    ("card", re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)"), _card),
    ("ssn", re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)"), None),
    ("iban", re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b"), None),
    ("account", re.compile(r"(?i)(?:account|acct|a/c|routing|aba|sort code|member)\s*(?:no\.?|number|#|num)?\s*[:#]?\s*(\d[\d -]{3,30}\d)"), None),
    ("phone", re.compile(r"(?<![\w+])(?:\+\d{1,3}[\s.-]?)?(?:\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4}(?!\d)"), None),
    ("phone", re.compile(r"(?<![\w+])\+\d[\d\s.-]{7,16}\d(?!\d)"), None),
    ("number", re.compile(r"(?<![\w.])\d{8,}(?![\w.])"), None),
]

_PLACEHOLDER = re.compile(r"\[(me|[a-z][a-z ]{1,30}? \d{1,4})\]", re.I)


@dataclass
class TokenMap:
    """Placeholder <-> original, kept on this Mac."""

    map_id: str
    originals: Dict[str, str] = field(default_factory=dict)  # "[person 1]" -> "Maya Q Example"
    keys: Dict[str, str] = field(default_factory=dict)  # normalised original -> "[person 1]"
    counts: Dict[str, int] = field(default_factory=dict)
    created: float = field(default_factory=time.time)

    def placeholder(self, kind: str, key: str, original: str) -> str:
        key = key.casefold().strip()
        if key in self.keys:
            return self.keys[key]
        if kind == "me":
            token = "[me]"
        else:
            self.counts[kind] = self.counts.get(kind, 0) + 1
            token = f"[{kind} {self.counts[kind]}]"
        self.keys[key] = token
        self.originals[token] = original
        return token

    def to_json(self) -> str:
        return json.dumps({"originals": self.originals, "keys": self.keys, "counts": self.counts})

    @classmethod
    def from_json(cls, map_id: str, data: str, created: float) -> "TokenMap":
        raw = json.loads(data)
        return cls(map_id, raw.get("originals", {}), raw.get("keys", {}), raw.get("counts", {}), created)


@dataclass
class Masked:
    text: str
    map_id: str
    placeholders: Dict[str, int]  # kind -> how many in this map
    labels: List[str]
    blocked: bool = False
    leaks: List[str] = field(default_factory=list)  # kinds of values still found after masking


@dataclass
class Unmasked:
    text: str
    restored: int
    unknown: List[str]


# -- the map store ------------------------------------------------------------------------

def _db_path() -> Path:
    from shield.core.paths import get_config_dir

    return get_config_dir() / "lifeios" / "masks.db"


def _connect() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE IF NOT EXISTS maps (id TEXT PRIMARY KEY, created REAL NOT NULL, data TEXT NOT NULL)")
    os.chmod(path, 0o600)
    conn.execute("DELETE FROM maps WHERE created < ?", (time.time() - KEEP_DAYS * 86400,))
    return conn


def _load(map_id: str) -> Optional[TokenMap]:
    with _connect() as conn:
        row = conn.execute("SELECT data, created FROM maps WHERE id = ?", (map_id,)).fetchone()
    return TokenMap.from_json(map_id, row[0], row[1]) if row else None


def _save(tokens: TokenMap) -> None:
    with _connect() as conn:
        conn.execute("INSERT OR REPLACE INTO maps (id, created, data) VALUES (?, ?, ?)",
                     (tokens.map_id, tokens.created, tokens.to_json()))


def forget(map_id: str) -> bool:
    with _connect() as conn:
        return conn.execute("DELETE FROM maps WHERE id = ?", (map_id,)).rowcount > 0


# -- masking ------------------------------------------------------------------------------

def _store():
    try:
        from shield.ontology.store import get_store

        store = get_store()
        return store if store.entities() else None
    except Exception:  # noqa: BLE001 - about-me is optional; patterns still apply
        return None


def _record_numbers() -> List[str]:
    """Passport, visa, license numbers from the records database, so they're
    masked even if they turn up in a note. Empty if there's no database."""
    try:
        from shield.records.store import exists, get_records

        return sorted(get_records().numbers(), key=len, reverse=True) if exists() else []
    except Exception:  # noqa: BLE001 - masking still runs on names and patterns
        return []


def _hits(text: str, store) -> List[Tuple[int, int, str, str, str]]:  # noqa: ANN001
    """(start, end, kind, key, original), non-overlapping, in order."""
    hits: List[Tuple[int, int, str, str, str]] = []

    def free(a: int, b: int) -> bool:
        return not any(x < b and a < y for x, y, *_ in hits)

    if store is not None:
        from shield.ontology.labels import scan

        me = store.me()
        for start, end, term in scan(text, store):
            if term.entity is not None:
                kind = "me" if me is not None and term.entity.id == me.id else term.entity.type
                key = f"entity:{term.entity.id}"
            else:
                kind = (term.attribute or "private").replace("_", " ")
                key = f"value:{term.text}"
            hits.append((start, end, kind, key, text[start:end]))
    for number in _record_numbers():
        for m in re.finditer(re.escape(number), text, re.I):
            if free(m.start(), m.end()):
                hits.append((m.start(), m.end(), "document number", f"doc:{number.casefold()}", m.group(0)))
    for kind, pattern, check in _PATTERNS:
        for m in pattern.finditer(text):
            if check is not None and not check(m):  # type: ignore[operator]
                continue
            start, end = (m.start(1), m.end(1)) if m.lastindex else (m.start(), m.end())
            if free(start, end):
                value = text[start:end]
                key = re.sub(r"[\s.()-]", "", value) if kind != "email" else value
                hits.append((start, end, kind, f"{kind}:{key}", value))
    return sorted(hits, key=lambda h: h[0])


def mask(text: str, map_id: str = "", *, store=None) -> Masked:  # noqa: ANN001
    """Mask *text*. Pass *map_id* to keep placeholders consistent with an
    earlier call; an unknown or expired id starts a new map."""
    store = store if store is not None else _store()
    tokens = _load(map_id) if map_id else None
    if tokens is None:
        tokens = TokenMap("m_" + secrets.token_hex(12))
    labels: List[str] = []
    blocked = False
    if store is not None:
        from shield.ontology.labels import mask as label_mask

        verdict = label_mask(text, store, purpose="cloud")
        labels, blocked = sorted(verdict.labels), verdict.blocked
    if blocked:
        return Masked("", tokens.map_id, dict(tokens.counts), labels, True)
    out, last = [], 0
    for start, end, kind, key, original in _hits(text, store):
        out.append(text[last:start])
        # The first way it was written is what comes back ("Maya", not "Maya Q Example").
        out.append(tokens.placeholder(kind, key, original))
        last = end
    out.append(text[last:])
    masked = "".join(out)
    _save(tokens)
    return Masked(masked, tokens.map_id, dict(tokens.counts), labels, False, leaks(masked, store))


def leaks(text: str, store=None) -> List[str]:  # noqa: ANN001
    """Kinds of private values still in *text* (a check after masking)."""
    found = []
    for start, end, kind, _key, _original in _hits(text, store):
        if not _PLACEHOLDER.fullmatch(text[start:end]):
            found.append(kind)
    return sorted(set(found))


def unmask(text: str, map_id: str) -> Unmasked:
    """Put the originals back. Placeholders the map doesn't know (the model
    invented "[person 9]") are left as they are and listed."""
    tokens = _load(map_id)
    if tokens is None:
        raise KeyError(map_id)
    by_lower = {k.lower(): v for k, v in tokens.originals.items()}
    restored, unknown = 0, []

    def repl(m: re.Match) -> str:
        nonlocal restored
        original = by_lower.get(m.group(0).lower())
        if original is None:
            unknown.append(m.group(0))
            return m.group(0)
        restored += 1
        return original

    return Unmasked(_PLACEHOLDER.sub(repl, text or ""), restored, sorted(set(unknown)))
