# ruff: noqa: E501
"""Spoken and typed list commands, answered without the model.

    "what do I need to buy from Costco?"      -> reads the Costco list
    "add milk, eggs and ghee to Patel Bros"   -> adds three items
    "we're out of olive oil"                  -> adds to the default list
    "I bought the eggs" / "cross off milk"    -> ticks them off
    "clear my Costco list"                    -> removes ticked items

Only your own words reach here (chat, talk mode, the phone shortcut). Text
from an email is never treated as a list command.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional

from shield.lists import names
from shield.lists.store import ListItem, ListRefused, ListsStore

_LEAD = r"^(?:(?:hey|hi|ok|okay)\s+\w+[,\s]+)?(?:please\s+|can you\s+|could you\s+|would you\s+|will you\s+)?"
_LIST = r"(?:my |the |our )?(?P<list>[\w'’&. -]+?)(?:\s+(?:shopping |grocery )?list)?"
_END = r"\s*(?:please)?\s*[.!]*\s*$"

_ADD = re.compile(
    _LEAD + r"(?:add|put|throw|stick|pop|include)\s+(?P<items>.+?)\s+(?:to|on|onto|in|into)\s+" + _LIST + _END,
    re.I,
)
_NEED_FROM = re.compile(
    r"^(?:i|we)\s+(?:also\s+)?(?:need|have)\s+to\s+(?:buy|get|pick up|grab)\s+(?P<items>.+?)\s+(?:from|at)\s+"
    + _LIST + _END
    + r"|^(?:i|we)\s+(?:also\s+)?need\s+(?P<items2>.+?)\s+from\s+" + _LIST.replace("?P<list>", "?P<list2>") + _END,
    re.I,
)
_OUT_OF = re.compile(
    r"^(?:i'?m|i am|we'?re|we are)\s+(?:all\s+)?(?:out of|low on|running low on|almost out of)\s+(?P<items>.+?)" + _END,
    re.I,
)
_REMOVE_FROM = re.compile(
    _LEAD + r"(?:remove|delete|take|cross|tick|check|strike|scratch)\s+(?:off\s+)?(?P<items>.+?)\s+(?:off|from|off of)\s+"
    + _LIST + _END,
    re.I,
)
_TICK = re.compile(
    _LEAD + r"(?:cross|tick|check|strike|scratch)\s+(?:off\s+)?(?P<items>.+?)(?:\s+off)?" + _END
    + r"|" + _LEAD.replace("^", "") + r"mark\s+(?P<items2>.+?)\s+as\s+(?:bought|done|got|purchased|picked up)" + _END,
    re.I,
)
_BOUGHT = re.compile(
    r"^(?:(?:i|we)\s+)?(?:just\s+|already\s+)?(?:bought|got|picked up|grabbed|purchased)\s+(?P<items>.+?)"
    r"(?:\s+(?:from|at)\s+" + _LIST + r")?" + _END,
    re.I,
)
_CLEAR = re.compile(
    _LEAD + r"(?:clear|empty|reset|clean up)\s+(?:out\s+)?" + _LIST + _END,
    re.I,
)
_SHOW = re.compile(
    _LEAD
    + r"(?:"
    r"what\s+(?:do|should|did|else do)\s+(?:i|we)\s+(?:still\s+)?(?:need\s+(?:to\s+)?)?(?:buy|get|pick up|grab|need)(?:\s+(?:from|at)\s+(?P<a>.+?))?"
    r"|what\s+(?:do|should)\s+(?:i|we)\s+need(?:\s+(?:from|at)\s+(?P<b>.+?))?"
    r"|do\s+(?:i|we)\s+need\s+anything\s+(?:from|at)\s+(?P<c>.+?)"
    r"|what(?:'s|\s+is|s)\s+(?:left\s+)?on\s+(?:my |the |our )?(?P<d>.+?)"
    r"|(?:show|read|list|tell)(?:\s+me)?\s+(?:my |the |our |what's on (?:my |the )?)?(?P<e>.+?)(?:\s+lists?)"
    r"|(?!(?:add|put|throw|stick|pop|include|clear|empty|reset|clean|remove|delete|take|cross|tick|check|"
    r"strike|scratch|mark|make|create|start|new|i|we)\b)(?:my |the |our )?(?P<f>[\w'’&. -]+?)\s+(?:shopping |grocery )?list"
    r")"
    r"(?:\s+(?:shopping |grocery )?lists?)?(?:\s+(?:today|now|this week))?\s*\??\s*$",
    re.I,
)

# Common pairs that are one item, not two.
_ONE_ITEM = (
    "mac and cheese", "salt and pepper", "half and half", "peanut butter and jelly",
    "chips and salsa", "rice and beans", "bread and butter", "fish and chips",
    "pork and beans", "cookies and cream", "sour cream and onion", "salt and vinegar",
    "dal and rice",
)


@dataclass
class Reply:
    text: str
    kind: str  # "show" | "add" | "tick" | "clear"
    refs: List[str] = field(default_factory=list)
    changed: bool = False


def split_items(text: str) -> List[str]:
    text = re.sub(r"\s+", " ", text).strip()
    protected = {}
    for i, phrase in enumerate(_ONE_ITEM):
        token = f"\x00{i}\x00"
        pattern = re.compile(re.escape(phrase), re.I)
        if pattern.search(text):
            protected[token] = pattern.search(text).group(0)
            text = pattern.sub(token, text)
    parts = re.split(r"\s*,\s*(?:and\s+|&\s+)?|\s+and\s+|\s+&\s+|\s+plus\s+|\s*;\s*", text)
    out = []
    for part in parts:
        for token, phrase in protected.items():
            part = part.replace(token, phrase)
        part = part.strip(" .")
        if part:
            out.append(part)
    return out


def spoken_join(words: List[str]) -> str:
    if len(words) <= 1:
        return "".join(words)
    return ", ".join(words[:-1]) + " and " + words[-1]


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _things(n: int) -> str:
    return "1 thing" if n == 1 else f"{n} things"


def _target(name: Optional[str], store: ListsStore, *, adding: bool) -> Optional[str]:
    """Canonical list for a spoken name; None means "not a list"."""
    if name is None:
        return None
    raw = name.strip()
    if names.normalise(raw) in {names.normalise(x) for x in names.NOT_LISTS} or raw.lower() in names.NOT_LISTS:
        return None
    found = names.resolve(raw, store.list_names())
    if found is None:
        return None
    if found == "" and adding:
        return names.settings().default_list or "Groceries"
    return found


def show(store: ListsStore, list_name: str) -> Reply:
    if list_name:
        items = store.items(list_name, include_done=False)
        if not items:
            return Reply(f"Your {list_name} list is empty.", "show")
        texts = [i.text for i in items]
        return Reply(
            f"From {list_name} you need {_things(len(items))}: {spoken_join(texts)}.",
            "show",
            [f"l{i.id}" for i in items],
        )
    groups = []
    refs = []
    total = 0
    for entry in store.lists():
        items = store.items(entry["name"], include_done=False)
        if not items:
            continue
        total += len(items)
        refs += [f"l{i.id}" for i in items]
        where = f"from {entry['name']}" if entry["is_store"] else f"on your {entry['name']} list"
        groups.append(f"{where}, {spoken_join([i.text for i in items])}")
    if not groups:
        return Reply("Your shopping lists are empty.", "show")
    return Reply(f"You need {_things(total)}: " + "; ".join(groups) + ".", "show", refs)


def _added_reply(list_name: str, added: List[ListItem], already: List[ListItem]) -> Reply:
    parts = []
    if added:
        parts.append(f"Added {spoken_join([i.text for i in added])} to {list_name}.")
    if already:
        verb = "is" if len(already) == 1 else "are"
        parts.append(f"{spoken_join([i.text for i in already])} {verb} already on the {already[0].list} list.")
    return Reply(_cap(" ".join(parts)), "add", [f"l{i.id}" for i in added + already], bool(added))


def handle(text: str, *, actor: str = "you", store: Optional[ListsStore] = None) -> Optional[Reply]:
    """Answer or carry out a list command; None if *text* isn't one."""
    q = re.sub(r"\s+", " ", (text or "")).strip()
    if not q or len(q) > 300:
        return None
    cfg = names.settings()
    if not getattr(cfg, "enabled", True):
        return None
    if store is None:
        from shield.lists import get_store

        store = get_store()
    try:
        return _handle(q, actor, store)
    except ListRefused as exc:
        return Reply(str(exc), "error")


def _plain(q: str) -> str:
    """Say the same thing more simply, for the patterns below.

    "Ask Sam to add Amul milk to buy from Costco" -> "add Amul milk to Costco"
    "add eggs to the shopping list for Costco"   -> "add eggs to Costco"
    """
    q = re.sub(r"^(?:(?:hey\s+)?(?:ask|tell)\s+(?:sam|samantha)\s+)?to\s+(?=(?:add|put)\b)", "", q, flags=re.I)
    q = re.sub(r"^(?:ask|tell)\s+(?:sam|samantha)\s+(?:to\s+)?", "", q, flags=re.I)
    q = re.sub(r"^(?:(?:hey|hi|ok|okay)\s+)?(?:sam|samantha)\b[,.!]?\s*", "", q, flags=re.I)
    # "read my list from Costco" -> "read my Costco list"
    q = re.sub(
        r"^((?:read|show|tell|give)(?:\s+me)?\s+|what(?:'s|\s+is|s)\s+(?:left\s+)?on\s+)"
        r"(?:my|the|our)\s+(?:(?:shopping|grocery)\s+)?list\s+(?:from|for|at)\s+(.+?)(\s*\??)$",
        lambda m: f"{m.group(1)}my {m.group(2)} list{m.group(3)}", q, flags=re.I,
    )
    if re.match(_LEAD + r"(?:add|put|throw|stick|pop|include)\b", q, re.I):
        q = re.sub(
            r"\s+(?:to|on|onto|in|into)\s+(?:(?:my|the|our)\s+)?(?:(?:shopping|grocery)\s+)?list\s+(?:for|at|from)\s+",
            " to ", q, flags=re.I,
        )
        q = re.sub(
            r"\s+(?:to|that i need to|we need to|i need to)\s+(?:buy|get|pick up|grab)\s+(?:from|at)\s+",
            " to ", q, flags=re.I,
        )
        q = re.sub(r"\s+(?:for|from|at)\s+(?=[\w'\u2019&. -]+$)", " to ", q, count=1, flags=re.I) if not re.search(r"\s(?:to|on|onto|into)\s", q, re.I) else q
    return q


def _handle(q: str, actor: str, store: ListsStore) -> Optional[Reply]:
    # Dictation types curly quotes ("What’s") and full stops.
    q = q.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    q = re.sub(r"[.!]+$", "", q.strip()).strip()
    q = _plain(q)
    question = q.endswith("?") or re.match(r"^(?:what|which|do|does|is|are|show|read|tell|list)\b", q, re.I)

    m = _SHOW.match(q)
    if m and question or (m and m.group("f")):
        spoken = next((m.group(g) for g in "abcdef" if m.group(g) is not None), "")
        if m.group("d") is not None and not re.search(r"list|grocer|shopping", q, re.I):
            # "what's on Saturday?" is a calendar question, not a list.
            target = names.resolve(spoken, store.list_names())
            if not target:
                return None
        else:
            target = _target(spoken, store, adding=False)
        if target is None:
            if m.group("d") is None:
                if re.search(r"\b(note|calendar|reminder|memor|email|mail|event)", spoken, re.I):
                    return None
                return Reply(f"You don't have a {names.display(spoken)} list.", "show")
            return None
        return show(store, target)

    m = _ADD.match(q)
    if m:
        target = _target(m.group("list"), store, adding=True)
        said_list = re.search(r"\blist\b", q, re.I)
        if target is None and said_list and names.normalise(m.group("list")) not in {names.normalise(x) for x in names.NOT_LISTS}:
            target = names.display(re.sub(r"^(?:my|the|our)\s+", "", m.group("list").strip(), flags=re.I))
        if target is None:
            return None  # "add lunch to my calendar" is for the assistant
        added, already = store.add(target, split_items(m.group("items")), actor)
        return _added_reply(target, added, already)

    m = _NEED_FROM.match(q)
    if m and not question:
        spoken = m.group("list") if m.group("list") is not None else m.group("list2")
        items = m.group("items") if m.group("items") is not None else m.group("items2")
        target = _target(spoken, store, adding=True)
        if target is None:
            return None
        added, already = store.add(target, split_items(items), actor)
        return _added_reply(target, added, already)

    m = _OUT_OF.match(q)
    if m:
        target = names.settings().default_list or "Groceries"
        items = split_items(m.group("items"))
        # Already on a shop's list? Then it's covered.
        open_items = store.items(include_done=False)
        from shield.lists.store import item_key

        fresh = [i for i in items if not any(item_key(o.text) == item_key(i) for o in open_items)]
        covered = [o for o in open_items if any(item_key(o.text) == item_key(i) for i in items)]
        added, already = store.add(target, fresh, actor) if fresh else ([], [])
        return _added_reply(target, added, already + covered)

    m = _REMOVE_FROM.match(q)
    if m:
        target = _target(m.group("list"), store, adding=False)
        if target is None:
            return None
        return _tick_reply(store, split_items(m.group("items")), target or None, actor, explicit=True)

    m = _TICK.match(q)
    if m:
        items = m.group("items") if m.group("items") is not None else m.group("items2")
        return _tick_reply(store, split_items(items), None, actor, explicit=True)

    m = _BOUGHT.match(q)
    if m and not question:
        target = _target(m.group("list"), store, adding=False) if m.group("list") else ""
        reply = _tick_reply(store, split_items(m.group("items")), target or None, actor, explicit=False)
        return reply

    m = _CLEAR.match(q)
    if m:
        spoken = m.group("list")
        if not re.search(r"\blist|grocer|shopping", q, re.I) and names.resolve(spoken, store.list_names()) in (None, ""):
            return None
        target = _target(spoken, store, adding=False)
        if target is None:
            return None
        count = store.clear(target or None, actor, done_only=False)
        where = f"the {target} list" if target else "your shopping lists"
        if not count:
            return Reply(f"{where[0].upper() + where[1:]} was already empty.", "clear")
        return Reply(f"Cleared {_things(count)} from {where}.", "clear", [], True)
    return _loose_question(q, store)


_ASKING = re.compile(r"\b(?:what|read|show|tell|list|need|buy|get|pick up|grab)\b", re.I)
_CHANGING = re.compile(
    r"\b(?:add|put|remove|delete|cross|tick|check off|clear|empty|bought|got|picked up|mark)\b", re.I
)
_OTHER_THINGS = re.compile(
    r"\b(?:e-?mails?|mail|messages?|inbox|calendar|events?|appointments?|meetings?|"
    r"notes?|reminders?|remind|weather|forecast|time|when|where|open|hours|directions)\b",
    re.I,
)


def mentioned_list(text: str, store: ListsStore) -> Optional[str]:
    """A shop or list named anywhere in *text* ("... from Costco today")."""
    words = names._words(text)
    candidates = list(getattr(names.settings(), "stores", []) or []) + store.list_names()
    default = (getattr(names.settings(), "default_list", "") or "").casefold()
    for candidate in candidates:
        if candidate.casefold() == default:
            continue
        for key in names._keys(candidate):
            n = len(key)
            if n and any(words[i : i + n] == key for i in range(len(words) - n + 1)):
                if len(key) == 1 and len(key[0]) <= 2:
                    continue  # "tj" inside a sentence is too easy to mishear
                return candidate
    return None


def _loose_question(q: str, store: ListsStore) -> Optional[Reply]:
    """Dictation rarely matches a pattern exactly: "what do I still need to
    buy at Costco today" or "Costco shopping please" still mean the list."""
    if not _ASKING.search(q) or _CHANGING.search(q) or _OTHER_THINGS.search(q):
        return None
    target = mentioned_list(q, store)
    if target:
        return show(store, target)
    if re.search(r"\b(?:shopping|grocery|groceries)\b", q, re.I):
        return show(store, "")
    return None


def _tick_reply(store: ListsStore, wanted: List[str], list_name: Optional[str], actor: str, *, explicit: bool) -> Optional[Reply]:
    ticked, missing = store.tick_matching(wanted, list_name, actor)
    if not ticked and not explicit:
        return None  # "I got an email" is not about the list
    parts = []
    if ticked:
        by_list = {}
        for item in ticked:
            by_list.setdefault(item.list, []).append(item.text)
        done = "; ".join(f"{spoken_join(v)} from {k}" for k, v in by_list.items())
        parts.append(f"Ticked off {done}.")
    if missing:
        where = f"the {list_name} list" if list_name else "your lists"
        verb = "isn't" if len(missing) == 1 else "aren't"
        parts.append(f"{spoken_join(missing)} {verb} on {where}.")
    return Reply(_cap(" ".join(parts)), "tick", [f"l{i.id}" for i in ticked], bool(ticked))
