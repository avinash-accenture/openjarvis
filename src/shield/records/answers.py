# ruff: noqa: E501
"""Sam's answers from records, with no model involved.

    "When does my passport expire?"
    "Is Maya's I-94 still valid?"
    "What documents expire in the next 6 months?"
    "Can we travel to Canada in April?"   "Are our papers OK for summer 2027?"
    "Until when can we travel abroad?"
    "What documents do I have on file?"

Answers give document names and dates only. A document number is never
said or shown: asking for one gets the command to see it on the Mac.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from shield.records.store import KINDS, Document, RecordsStore

# -- what the question is about ------------------------------------------------------------

_KIND_WORDS: Tuple[Tuple[str, str], ...] = (
    ("passport", r"\bpassports?\b"),
    ("i94", r"\bi-?\s?94s?\b|\bauthori[sz]ed stay\b"),
    ("i797", r"\bi-?\s?797s?\b|\bapproval notice\b"),
    ("ead", r"\beads?\b|\bwork permits?\b|\bemployment authori[sz]ation\b"),
    ("advance_parole", r"\badvance parole\b|\bi-?\s?512\b|\bcombo card\b"),
    ("green_card", r"\bgreen cards?\b|\bpr card\b"),
    ("canada_visa", r"\bcanad\w*\s+(?:visitor\s+)?visas?\b|\btrv\b"),
    ("us_visa", r"\b(?:us\s+|h-?1b?\s+|h-?4\s+|l-?1\s+)?visa(?:s|\s+stamps?)?\b(?!\s+(?:card|credit|debit|signature|infinite|gift|rewards))"),
    ("eta", r"\besta\b|\belectronic travel authori[sz]ation\b|\bcanad\w*\s+eta\b"),
    ("drivers_license", r"\bdriv(?:er'?s?|ing)\s+licen[cs]es?\b|\bdl\b|(?<!business )(?<!fishing )(?<!hunting )(?<!marriage )(?<!software )(?<!liquor )(?<!real estate )(?<!nursing )(?<!medical )(?<!pilot's )(?<!pilot )\blicen[cs]es?\b"),
    ("state_id", r"\bstate\s+ids?\b|\breal\s?id\b"),
    ("global_entry", r"\bglobal entry\b|\btsa\s+pre\s?check\b|\bnexus\b"),
    ("oci", r"\boci(?:\s+cards?)?\b"),
)
# Commands and other domains that merely mention a document ("remind me to
# renew my passport", "emails about the visa") aren't records questions.
_ELSEWHERE = re.compile(
    r"^(?:(?:hey |ok |okay )?(?:sam|samantha)[,:]?\s+)?(?:please\s+)?(?:add|remind|set|create|schedule|send|email|text|book|put|make|note|remember|forget|cancel|undo|draft|reply|write|save|find|search|look up)\b"
    r"|\b(?:reminders?|e-?mails?|mails?|messages?|inbox|notes?|calendar|events?|appointments?|meetings?|(?:shopping|grocery|costco|to-?do) lists?)\b")
_GENERIC = re.compile(r"\b(?:documents?|docs|papers|paperwork|records|immigration (?:papers|documents)|travel documents)\b")
_NUMBER = re.compile(r"\b(?:number|numbers|no\.|#)\b")
_TRIP = re.compile(r"\b(?:travel(?:l?ing)?|trip|fly|flying|vacation|holiday|visit(?:ing)?|go(?:ing)?\s+(?:to|abroad|overseas))\b")
_TRIP_ASK = re.compile(r"\b(?:can|could|may|ok|okay|fine|good|ready|able|allowed|safe|problems?|issues?|anything stop|work for|valid)\b")
_WINDOW = re.compile(r"\b(?:until when|how long can|till when|up to when|latest (?:we|i) can|travel windows?|when can (?:we|i|\w+)\s+(?:travel|fly|go))\b")
_DUE = re.compile(r"\b(?:expir\w*|renew\w*|due|coming up)\b")
_LIST = re.compile(r"\b(?:what|which|list|show|have|on file|got)\b")
_EXPIRY = re.compile(r"\b(?:expir\w*|valid|renew\w*|when|how long|good (?:until|till|through)|still good|date|due|until)\b")

_ME = re.compile(r"\b(?:i|me|mine|myself)\b|\bmy\b(?!\s+(?:wife|husband|spouse|partner|daughter|son|kids?|children|child|mom|mother|dad|father|family|brother|sister|parents?|in-laws?)\b)")
_ALL = re.compile(r"\b(?:we|us|our|ours|family|everyone|everybody|all of us|each of us|both of us)\b")

_MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"], 1)}
_MONTHS.update({k[:3]: v for k, v in list(_MONTHS.items())})
_MONTHS["sept"] = 9

_STATES = {
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware", "florida",
    "georgia", "hawaii", "idaho", "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine",
    "maryland", "massachusetts", "michigan", "minnesota", "mississippi", "missouri", "montana", "nebraska",
    "nevada", "new hampshire", "new jersey", "new mexico", "new york", "north carolina", "north dakota", "ohio",
    "oklahoma", "oregon", "pennsylvania", "rhode island", "south carolina", "south dakota", "tennessee", "texas",
    "utah", "vermont", "virginia", "washington", "west virginia", "wisconsin", "wyoming", "puerto rico",
    "orlando", "miami", "disney world", "disneyland", "las vegas", "chicago", "boston", "san francisco",
    "los angeles", "seattle", "nyc", "new york city", "dc", "washington dc", "the us", "the usa", "the states",
}


@dataclass
class Ask:
    kind: str  # number | expiry | due | trip | windows | list
    kinds: List[str] = field(default_factory=list)
    whose: List[str] = field(default_factory=list)  # empty = everyone on file
    start: Optional[date] = None
    end: Optional[date] = None
    span: str = ""
    destination: str = ""
    months: int = 6


@dataclass
class RecordsAnswer:
    text: str
    intent: str


def _kinds(q: str) -> List[str]:
    found = []
    for kind, pattern in _KIND_WORDS:
        if re.search(pattern, q):
            if kind == "us_visa" and "canada_visa" in found:
                continue
            found.append(kind)
    if "canada_visa" in found and "us_visa" in found and not re.search(r"\bus\s+visa|\bh-?\d", q):
        found.remove("us_visa")
    return found


def _people(q: str, store: RecordsStore) -> List[str]:
    """Whose documents the question is about ("me" or record names); [] = everyone."""
    on_file = sorted({d.whose for d in store.documents()})
    found: List[str] = []
    try:
        from shield.ontology.live import refresh
        from shield.ontology.store import get_store

        refresh()
        for entity in get_store().mentioned(q):
            found.append("me" if entity.is_me else entity.name)
    except Exception:  # noqa: BLE001 - records work without about-me
        pass
    for name in on_file:
        if name == "me" or name in found:
            continue
        variants = {name.lower(), name.lower().split()[0]}
        if any(re.search(rf"(?<![\w']){re.escape(v)}(?:'s)?(?![\w])", q) for v in variants if len(v) > 1):
            found.append(name)
    if _ALL.search(q):
        return []
    if _ME.search(q) and "me" not in found:
        found.insert(0, "me")
    return list(dict.fromkeys(found))


def _month_span(month: int, year: Optional[int], today: date) -> Tuple[date, date]:
    if year is None:
        year = today.year if month >= today.month else today.year + 1
    start = date(year, month, 1)
    end = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1))
    return start, end


def _season(q: str, today: date) -> Optional[Tuple[date, date, str]]:
    year_m = re.search(r"\b(20\d\d)\b", q)
    year = int(year_m.group(1)) if year_m else None
    seasons = (
        (r"\bsummer\b", (6, 15), (8, 31), "summer"),
        (r"\bspring break\b|\bspring\b", (3, 15), (4, 20), "spring break"),
        (r"\bthanksgiving\b", (11, 20), (11, 30), "Thanksgiving"),
        (r"\bwinter (?:break|holidays?|vacation)\b|\bchristmas\b|\bholidays\b|\bwinter\b", (12, 20), (1, 3), "the winter holidays"),
        (r"\bfall\b|\bautumn\b", (9, 22), (11, 15), "fall"),
    )
    for pattern, (sm, sd), (em, ed), label in seasons:
        if re.search(pattern, q):
            y = year or today.year
            start = date(y, sm, sd)
            end = date(y + (em < sm), em, ed)
            if year is None and end < today:
                start, end = date(y + 1, sm, sd), date(y + 1 + (em < sm), em, ed)
            return start, end, f"{label} {start.year}" if em >= sm else f"{label} {start.year}-{str(end.year)[2:]}"
    return None


def _one_date(text: str, today: date) -> Optional[date]:
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"\b(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(20\d\d))?\b", text)
    if m:
        year = int(m.group(3)) if m.group(3) else today.year
        d = date(year, _MONTHS[m.group(1)], int(m.group(2)))
        if not m.group(3) and d < today:
            d = d.replace(year=year + 1)
        return d
    return None


def _when(q: str, today: date) -> Optional[Tuple[date, date, str]]:
    """The trip's dates: a range, a month, a season, or a day (a week assumed)."""
    m = re.search(r"\b(?:from|between)\s+(.+?)\s+(?:to|and|until|till|-)\s+(.+?)(?:\?|$|\s+(?:to|for|in)\s)", q)
    if m:
        try:
            a, b = _one_date(m.group(1), today), _one_date(m.group(2), today)
        except ValueError:
            a = b = None
        if a and b:
            if b < a:
                b = b.replace(year=b.year + 1)
            return a, b, f"{_fmt(a)} to {_fmt(b)}"
    season = _season(q, today)
    if season:
        return season
    m = re.search(r"\bin\s+(\d{1,2})\s+months?\b", q)
    if m:
        target = today.month - 1 + int(m.group(1))
        start, end = _month_span(target % 12 + 1, today.year + target // 12, today)
        return start, end, start.strftime("%B %Y")
    if re.search(r"\bnext month\b", q):
        target = today.month % 12 + 1
        start, end = _month_span(target, today.year + (today.month == 12), today)
        return start, end, start.strftime("%B %Y")
    try:
        day = _one_date(q, today)
    except ValueError:
        day = None
    if day:
        return day, day + timedelta(days=7), f"from {_fmt(day)} (a week assumed)"
    m = re.search(r"\b(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\b\.?(?:\s+(20\d\d))?", q)
    if m and not (m.group(1) == "may" and not re.search(r"\b(?:in|during|for|this|next|of)\s+may\b|\bmay\s+20\d\d\b", q)):
        start, end = _month_span(_MONTHS[m.group(1)], int(m.group(2)) if m.group(2) else None, today)
        return start, end, start.strftime("%B %Y")
    m = re.search(r"\b(?:next year|in (20\d\d))\b", q)
    if m:
        y = int(m.group(1)) if m.group(1) else today.year + 1
        return date(y, 1, 1), date(y, 12, 31), str(y)
    return None


_PLACE = re.compile(r"\b(?:to|visit(?:ing)?|in)\s+((?:the\s+)?[a-z][a-z .'-]*?)(?=\s+(?:in|on|for|during|this|next|from|between|by|around|over|and|with|at|before|after|until)\b|[?.!,]|$)")
_NOT_PLACE = re.compile(r"(?:\d|summer|spring|winter|fall|autumn|christmas|thanksgiving|holidays?|travel|go\b|fly|the (?:summer|spring|winter|holidays)|renew|expire|be\b|do\b|have\b|get\b|take\b|make\b)")


def _destination(q: str) -> str:
    if re.search(r"\b(?:abroad|overseas|international\w*|out of the (?:country|us))\b", q):
        return "abroad"
    if re.search(r"\b(?:domestic\w*|within the (?:us|country)|in the (?:us|country)|in-country)\b", q):
        return "us"
    for m in _PLACE.finditer(q):
        place = m.group(1).strip()
        first = place.split()[0] if place else ""
        if place and first not in _MONTHS and not _NOT_PLACE.match(place):
            return "us" if place in _STATES else place
    return ""


_RULE_ASK = re.compile(r"\b(?:apply|applies|allowed|eligible|eligibility|required|requirements?|rules?|law|policy|"
                       r"fees?|cost|costs|process|processing|revalidation|grace period|lottery|cap|explain|difference|"
                       r"can (?:an?|the)\b|holders?|spouses? get)\b", re.I)
_RULE_ASK_WEAK = re.compile(r"\b(?:need|needs|how (?:do|does|much))\b", re.I)


def parse(question: str, today: date, store: Optional[RecordsStore] = None) -> Optional[Ask]:
    """What *question* asks of records, or None if it isn't about them. Reads only."""
    q = " ".join((question or "").lower().replace("’", "'").split())
    if not q or len(q) > 300 or _ELSEWHERE.search(q):
        return None
    if store is None:
        from shield.records import store as records_store

        if not records_store.exists():
            return None
        store = records_store.get_records()
    if not store.documents():
        return None
    kinds = _kinds(q)
    generic = bool(_GENERIC.search(q))
    trip = bool(_TRIP.search(q))
    destination = _destination(q) if trip else ""
    if not kinds and not generic and not (trip and (destination or re.search(r"\babroad|overseas|international", q))):
        return None
    if _RULE_ASK.search(q) or (_RULE_ASK_WEAK.search(q) and not any(r.search(q) for r in (_WINDOW, _DUE, _EXPIRY, _TRIP_ASK))):
        return None  # a question about the rules, not your dates: the Chief of Staff answers it
    if kinds and _NUMBER.search(q) and not re.search(r"\bnumber of\b|\bhow many\b", q):
        return Ask("number", kinds)
    whose = _people(q, store)
    if _WINDOW.search(q):
        return Ask("windows", kinds, whose, destination=_destination(q) if trip else "")
    span = _when(q, today) if (trip or _TRIP_ASK.search(q)) else None
    if (trip and (_TRIP_ASK.search(q) or kinds or generic)) or ((kinds or generic) and _TRIP_ASK.search(q) and span and not _DUE.search(q)):
        domestic_id = kinds and set(kinds) <= {"drivers_license", "state_id"}
        ask = Ask("trip", kinds, whose, destination=destination or ("us" if domestic_id else "abroad"))
        if span:
            ask.start, ask.end, ask.span = span
        return ask
    if _DUE.search(q) and (generic or not kinds or len(kinds) > 1 or re.search(r"\b(?:anything|what|which|any)\b", q)) and not (kinds and len(kinds) == 1 and re.search(r"\bwhen\b|\bmy\b|'s\b", q)):
        m = re.search(r"\b(?:next|within|in)\s+(\d{1,2})\s+months?\b", q)
        months = int(m.group(1)) if m else 12 if re.search(r"\b(?:this|next) year|\b12 months|\ba year\b", q) else 6
        return Ask("due", kinds, whose, months=months)
    if kinds and _EXPIRY.search(q):
        return Ask("expiry", kinds, whose)
    if (generic or kinds) and _LIST.search(q):
        return Ask("list", kinds, whose)
    if kinds:
        return Ask("expiry", kinds, whose)
    return None


# -- answers -------------------------------------------------------------------------------


def _fmt(d: date) -> str:
    return d.strftime("%b %-d, %Y")


def _left(d: date, today: date) -> str:
    days = (d - today).days
    if days < 0:
        return f"expired {_fmt(d)}"
    if days == 0:
        return "expires today"
    if days < 45:
        return f"expires {_fmt(d)} ({days} days)"
    months = round(days / 30.4)
    return f"expires {_fmt(d)} (about {months} months)" if months < 24 else f"expires {_fmt(d)} (about {days / 365.25:.0f} years)"


_PROPER = ("I-", "US ", "Canada", "Global", "OCI", "Electronic")


def _label(doc: Document) -> str:
    """"passport", "I-94 (authorized stay)": as it reads mid-sentence."""
    if doc.label:
        return doc.label
    name = KINDS.get(doc.kind, doc.kind)
    return name if name.startswith(_PROPER) else name[0].lower() + name[1:]


def _who(whose: str, possessive: bool = False, capital: bool = False) -> str:
    if whose == "me":
        word = "your" if possessive else "you"
        return word.capitalize() if capital else word
    return f"{whose}'s" if possessive else whose


def _renew_hint(doc: Document, d: date, today: date) -> str:
    days = (d - today).days
    if doc.kind in ("i94", "i797"):
        return " Talk to your attorney about an extension." if days <= 200 else ""
    if days < 0:
        return " Renew it before relying on it."
    if days <= 200:
        return " Time to start the renewal."
    return ""


def _scope(store: RecordsStore, whose: List[str]) -> List[str]:
    on_file = sorted({d.whose for d in store.documents()}, key=lambda w: (w != "me", w))
    return [w for w in whose] if whose else on_file


def _expiry(ask: Ask, store: RecordsStore, today: date) -> str:
    lines = []
    for person in _scope(store, ask.whose):
        docs = store.documents(person)
        for kind in ask.kinds:
            mine = sorted((d for d in docs if d.kind == kind), key=lambda d: d.expires or "", reverse=True)
            if not mine:
                if ask.whose:  # only say "not on file" for someone the question named
                    lines.append(f"I don't have {_who(person, True)} {_label(Document(0, kind, person, '', '', '', '', '', False, False, ''))} in records. "
                                 f"Add it on the Mac: shield records add {kind}")
                continue
            for doc in mine:
                d = doc.expires_on()
                label = _label(doc)
                if d is None:
                    lines.append(f"{_who(person, True, True)} {label} is on file without an expiry date.")
                else:
                    lines.append(f"{_who(person, True, True)} {label} {_left(d, today)}.{_renew_hint(doc, d, today)}")
    if not lines:
        names = ", ".join(KINDS[k] for k in ask.kinds)
        return f"Records has no {names} on file yet. Add one on the Mac: shield records add {ask.kinds[0]}"
    return "\n".join(lines)


def _due(ask: Ask, store: RecordsStore, today: date) -> str:
    from shield.records.rules import months_after

    limit = months_after(today, ask.months)
    people = set(_scope(store, ask.whose))
    docs = [d for d in store.documents() if d.whose in people and d.expires_on() is not None
            and (not ask.kinds or d.kind in ask.kinds)]
    soon = sorted((d for d in docs if d.expires_on() <= limit), key=lambda d: d.expires_on())
    if not soon:
        later = sorted(docs, key=lambda d: d.expires_on())
        text = f"Nothing on file expires in the next {ask.months} months."
        if later:
            d = later[0]
            text += f" Next up: {_who(d.whose, True)} {_label(d)} {_left(d.expires_on(), today)}."
        return text
    lines = [f"Expired or expiring in the next {ask.months} months:"]
    for d in soon:
        lines.append(f"- {_who(d.whose, True, True)} {_label(d)} {_left(d.expires_on(), today)}")
    lines.append("Passports and visas can take months to renew; start the earliest first.")
    return "\n".join(lines)


def _list(ask: Ask, store: RecordsStore, today: date) -> str:
    lines = []
    for person in _scope(store, ask.whose):
        docs = [d for d in store.documents(person) if not ask.kinds or d.kind in ask.kinds]
        if not docs:
            lines.append(f"{_who(person, capital=True)}: nothing on file" + (" of that kind." if ask.kinds else "."))
            continue
        items = []
        for d in sorted(docs, key=lambda d: (d.kind, d.expires or "")):
            exp = d.expires_on()
            items.append(f"{d.name}: {_left(exp, today)}" if exp else f"{d.name}: no expiry date")
        lines.append(f"{'You have' if person == 'me' else person + ' has'} on file: " + "; ".join(items) + ".")
    lines.append("Numbers stay hidden; on the Mac: shield records show <id> --reveal")
    return "\n".join(lines)


def _near_windows(ask: Ask, store: RecordsStore, today: date, place: str) -> str:
    """Canada or Mexico: an expired US visa stamp doesn't stop a trip of 30
    days or less (automatic visa revalidation), so the window is longer."""
    from shield.chief import rules as chief_rules
    from shield.chief.travel import PLACES
    from shield.records.rules import travel_windows

    name = PLACES[place]
    windows = travel_windows(store, today)
    lines, ends, uses_avr = [], [], False
    for person in _scope(store, ask.whose):
        w = windows.get(person)
        who, whose = _who(person, capital=True), _who(person, True, True)
        until_s = (w or {}).get(f"{place}_until")
        if not w or not until_s:
            lines.append(f"{who}: can't tell ({(w or {}).get('limited_by', 'nothing on file')}).")
            continue
        until, by = date.fromisoformat(until_s), w[f"{place}_limited_by"]
        ends.append(until)
        if until <= today:
            if by.startswith("passport"):
                lines.append(f"{whose} passport has under 6 months left (since {_fmt(until)}): renew it before visiting {name}.")
            else:
                lines.append(f"{whose} {by} ended {_fmt(until)}: {who.lower() if person != 'me' else 'you'} can't visit {name} until that's sorted.")
            continue
        line = f"{who} can visit {name} (trips of 30 days or less) until about {_fmt(until)}, limited by the {by}."
        if by == "US visa stamp":
            line += (" If " + ("your" if person == "me" else "their") + " I-94 is valid, automatic visa revalidation may allow "
                     "coming back on an expired stamp: add the I-94 (shield records add i94) to check.")
        if w.get("canada_avr") and w["international_until"] and w["international_until"] < until_s and w["limited_by"] == "US visa stamp":
            uses_avr = True
            line += (f" {whose} US visa stamp " + ("has expired" if date.fromisoformat(w["international_until"]) <= today
                                                    else f"expires {_fmt(date.fromisoformat(w['international_until']))}")
                     + ", but automatic visa revalidation lets " + ("you" if person == "me" else "them") + " come back on it.")
        if place == "canada" and w.get("us_citizen"):
            line += " US citizen: no Canada visa or eTA, just the passport."
        elif place == "canada" and not w.get("canada_visa_on_file"):
            line += " No Canada visitor visa on file: check whether " + ("you need" if person == "me" else "they need") + " one (it depends on citizenship)."
        lines.append(line)
    if not ask.whose and len(ends) > 1:
        lines.append(f"Together: until about {_fmt(min(ends))}." if min(ends) > today else "Together: not until the issue above is sorted.")
    if uses_avr:
        rule = chief_rules.get("us.avr")
        lines.append("Automatic visa revalidation (22 CFR 41.112(d)) needs: " + "; ".join(rule.conditions) + ". "
                     + rule.advice + " " + chief_rules.status_line("us.avr"))
    if place == "canada":
        lines.append("Entering Canada: " + chief_rules.get("canada.visitor").advice + " " + chief_rules.status_line("canada.visitor"))
    return "\n".join(lines)


def _windows(ask: Ask, store: RecordsStore, today: date) -> str:
    from shield.chief.travel import place_of
    from shield.records.rules import travel_windows

    place = place_of(ask.destination)
    if place:
        return _near_windows(ask, store, today, place)
    windows = travel_windows(store, today)
    lines = []
    for person in _scope(store, ask.whose):
        w = windows.get(person)
        if w is None:
            lines.append(f"{_who(person, capital=True)}: nothing on file.")
            continue
        if not w["international_until"]:
            lines.append(f"{_who(person, capital=True)}: can't tell ({w['limited_by']}).")
            continue
        until = date.fromisoformat(w["international_until"])
        verb = "can travel" if person == "me" else "can travel"
        if until <= today:
            if w["limited_by"].startswith("passport"):
                lines.append(f"{_who(person, True, True)} passport has under 6 months left (since {_fmt(until)}): "
                             "many countries and airlines won't accept it. Renew it before planning a trip abroad.")
            else:
                lines.append(f"{_who(person, True, True)} {w['limited_by']} has expired ({_fmt(until)}): sort it out before travelling abroad.")
        else:
            line = f"{_who(person, capital=True)} {verb} internationally (and come back) until about {_fmt(until)}, limited by the {w['limited_by']}."
            if w.get("canada_until") and w["canada_until"] < w["international_until"]:
                line += f" Canada: until {_fmt(date.fromisoformat(w['canada_until']))}."
            lines.append(line)
    if not ask.whose and len(lines) > 1:
        dates = [date.fromisoformat(w["international_until"]) for w in windows.values() if w.get("international_until")]
        if dates and len(dates) == len(windows):
            first = min(dates)
            lines.append(f"Together: until about {_fmt(first)}." if first > today else
                         "Together: not until the renewal above is done.")
    if any(w.get("canada_avr") and w.get("limited_by") == "US visa stamp" for p, w in windows.items() if p in _scope(store, ask.whose)):
        lines.append("Canada or Mexico, 30 days or less, may still work on an expired visa stamp (automatic visa "
                     "revalidation): ask \"when can we travel to Canada?\"")
    lines.append("Based on passports (6 months' validity) and visa, I-797, EAD, green card and I-94 dates on file.")
    return "\n".join(lines)


def _oci_note(dest: str, people: List[str], store: RecordsStore) -> str:
    """India: an OCI card is a lifelong visa for its holder."""
    if "india" not in (dest or ""):
        return ""
    oci = [p for p in people if any(d.kind == "oci" for d in store.documents(p))]
    if not oci:
        return ""
    return ("OCI card on file for " + ", ".join(_who(p) for p in oci) + ": it works as a lifelong visa for India; "
            "carry it with the passport.")


def _trip(ask: Ask, store: RecordsStore, today: date) -> str:
    from shield.records.rules import trip_check

    if ask.start is None:
        return _windows(ask, store, today).replace(
            "Based on", "You didn't say when, so here's until when travel works. Based on", 1)
    people = _scope(store, ask.whose)
    dest = ask.destination
    where = "an international trip" if dest == "abroad" else "a trip within the US" if dest == "us" else f"a trip to {dest.title()}"
    from shield.chief.travel import place_of

    approx = " to " not in ask.span and "assumed" not in ask.span  # a month or a season
    end, shortened = ask.end, False
    if approx and place_of(dest) and (ask.end - ask.start).days > 30:
        # "Canada over spring break": check a trip of up to 30 days in that
        # window (automatic visa revalidation covers 30 days or less).
        end, shortened = ask.start + timedelta(days=30), True
    issues = trip_check(store, ask.start, end, "" if dest == "us" else dest, people, today)
    head = f"For {where}, {ask.span}" if not approx else \
        f"For {where}, {ask.span} ({_fmt(ask.start)} to {_fmt(ask.end)})"
    if shortened:
        head += f", checked as a trip of up to 30 days ({_fmt(ask.start)} to {_fmt(end)})"
    if not issues:
        names = ", ".join(_who(p) for p in people)
        oci = _oci_note(dest, people, store)
        return f"{head}: the documents on file look fine for {names}." + (f"\n{oci}" if oci else "")
    lines = [f"{head}:"]
    order = {"blocker": "Blocker", "warning": "Check", "note": "Note"}
    grouped: Dict[tuple, List[str]] = {}
    for issue in issues:
        grouped.setdefault((issue.level, issue.text), []).append(issue.whose)
    for (level, text), owners in grouped.items():
        who = "everyone" if len(owners) == len(people) > 1 else ", ".join(_who(o) for o in owners)
        lines.append(f"- {order[level]} for {who}: {text}")
    clear = [p for p in people if not any(i.whose == p and i.level != "note" for i in issues)]
    if clear and len(clear) < len(people):
        lines.append("Fine for " + ", ".join(_who(p) for p in clear) + ".")
    if any("automatic visa revalidation lets" in i.text for i in issues):
        from shield.chief import rules as chief_rules

        rule = chief_rules.get("us.avr")
        lines.append("Automatic visa revalidation (22 CFR 41.112(d)) needs: " + "; ".join(rule.conditions) + ". " + rule.advice)
    if place_of(dest) == "canada":
        from shield.chief import rules as chief_rules

        lines.append("Entering Canada: " + chief_rules.get("canada.visitor").advice + " " + chief_rules.status_line("canada.visitor"))
    elif _oci_note(dest, people, store):
        lines.append(_oci_note(dest, people, store))
    elif dest not in ("abroad", "us"):
        lines.append(f"Entry rules for {dest.title()} (visas, eTA) aren't in records; check before booking.")
    return "\n".join(lines)


_INTENTS = {"number": "records.number", "expiry": "records.expiry", "due": "records.due", "trip": "records.trip",
            "windows": "records.windows", "list": "records.list"}


def answer(question: str, today: date, store: Optional[RecordsStore] = None) -> Optional[RecordsAnswer]:
    if store is None:
        from shield.records import store as records_store

        if not records_store.exists():
            return None
        store = records_store.get_records()
    ask = parse(question, today, store)
    if ask is None:
        return None
    if ask.kind == "number":
        text = ("I don't say or show document numbers, even here. On the Mac: shield records list, "
                "then shield records show <id> --reveal")
    else:
        text = {"expiry": _expiry, "due": _due, "trip": _trip, "windows": _windows, "list": _list}[ask.kind](ask, store, today)
    return RecordsAnswer(text, _INTENTS[ask.kind])


def intents() -> Dict[str, str]:
    return dict(_INTENTS)
