# ruff: noqa: E501
"""Which list a spoken name means: "traders joe", "TJ's" -> "Trader Joe's"."""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional, Tuple

#: Words that mean "the shopping list" without naming a shop.
GENERIC = frozenset(
    {
        "", "grocery", "groceries", "shopping", "store", "the store", "list",
        "my list", "grocery store", "supermarket", "shopping list", "grocery list",
    }
)
#: Lists that belong to other parts of SHIELD or to Apple apps.
NOT_LISTS = frozenset(
    {
        "calendar", "calender", "schedule", "agenda", "diary", "reminder",
        "reminders", "note", "notes", "memory", "contacts", "contact",
        "email", "inbox", "to do", "todo", "to-do", "playlist", "watchlist",
    }
)


class _Defaults:
    stores = ["Costco", "Trader Joe's", "Patel Brothers"]
    default_list = "Groceries"
    aliases: Dict[str, str] = {}
    people: Dict[str, str] = {}
    enabled = True


def _fixed(value, kind):
    """A list/table setting, also if it was saved as text."""
    if isinstance(value, kind):
        return value
    if isinstance(value, str):
        try:
            from shield.cli.config_cmd import parse_container

            return parse_container(value, kind)
        except Exception:  # noqa: BLE001
            pass
    return kind()


def settings():
    try:
        from shield.core.config import load_config

        cfg = load_config().lists
        cfg.stores = _fixed(cfg.stores, list)
        cfg.aliases = _fixed(cfg.aliases, dict)
        cfg.people = _fixed(cfg.people, dict)
        return cfg
    except Exception:  # noqa: BLE001
        return _Defaults()


def _words(text: str) -> Tuple[str, ...]:
    """Lower case words without apostrophes, 's' or filler: 'Trader Joe's'
    and 'traders joe' both give ('trader', 'joe')."""
    text = text.lower().replace("’", "'").replace("&", " and ")
    words = re.findall(r"[a-z0-9']+", text)
    out = []
    for word in words:
        word = word.replace("'", "")
        if word in ("my", "the", "our", "a", "list", "lists", "store", "shop", "brothers", "bros", "brother"):
            if word in ("brothers", "bros", "brother"):
                out.append("brother")
            continue
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        out.append(word)
    return tuple(out)


def _keys(name: str) -> List[Tuple[str, ...]]:
    words = _words(name)
    keys = [words]
    if len(words) > 1:
        keys.append(("".join(words),))  # "traderjoe"
        initials = "".join(w[0] for w in words)
        keys.append((initials,))  # "tj", "pb"
        keys.append((initials + "s",))  # "tjs"
        keys.append((words[0],))  # "patel", "trader"
    return keys


def normalise(name: str) -> str:
    return " ".join(_words(name))


def resolve(name: str, existing: Iterable[str] = (), cfg=None) -> Optional[str]:
    """The list *name* means, or None if it names no known list.

    Returns "" for a generic name ("my shopping list"): all shopping lists
    when reading, the default list when adding.
    """
    cfg = cfg or settings()
    raw = re.sub(r"\s+", " ", (name or "").lower().replace("’", "'")).strip(" .?!")
    raw = re.sub(r"^(?:my|the|our)\s+", "", raw)
    raw = re.sub(r"\s+(?:shopping|grocery)?\s*list$", "", raw).strip()
    if raw in GENERIC:
        return ""
    for alias, target in (getattr(cfg, "aliases", {}) or {}).items():
        if normalise(alias) == normalise(raw):
            return str(target)
    wanted = _words(raw)
    if not wanted:
        return ""
    default = str(getattr(cfg, "default_list", "") or "")
    if default and wanted == _words(default):
        return default
    candidates: List[str] = list(getattr(cfg, "stores", []) or []) + [n for n in existing]
    seen = set()
    first_words: Dict[Tuple[str, ...], List[str]] = {}
    for candidate in candidates:
        if candidate.lower() in seen:
            continue
        seen.add(candidate.lower())
        keys = _keys(candidate)
        if wanted in keys[:-1] or (len(keys) == 1 and wanted == keys[0]):
            return candidate
        if len(keys) > 1:
            first_words.setdefault(keys[-1], []).append(candidate)
    shared = first_words.get(wanted, [])
    if len(shared) == 1:
        return shared[0]
    return None


def display(name: str) -> str:
    """How a new list is named when you invent one: 'wegmans' -> 'Wegmans'."""
    name = re.sub(r"\s+", " ", name).strip(" .?!")
    return " ".join(w if any(c.isupper() for c in w) else w.capitalize() for w in name.split(" "))


def person(login: str, cfg=None) -> str:
    """A short name for a Tailscale login ('priya@example.com' -> 'priya')."""
    login = (login or "").strip()
    if not login:
        return "you"
    cfg = cfg or settings()
    people = {k.lower(): v for k, v in (getattr(cfg, "people", {}) or {}).items()}
    if login.lower() in people:
        return str(people[login.lower()])
    return login.split("@", 1)[0]
