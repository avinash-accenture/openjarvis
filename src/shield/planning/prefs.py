# ruff: noqa: E501
"""Travel preferences and the wishlist, from about-me.toml.

On you (``[me]``)::

    home_airport = ["EWR", "JFK"]        # the first is your preferred airport
    preferred_airline = ["United", "JetBlue"]

The wishlist, one entry per place::

    [[wish]]
    place = "Orlando"
    airport = "MCO"                      # or ["MCO", "SFB"]; leave out for a drive
    country = "US"                       # leave out for the US
    days = "4-7"                         # trip length that suits it
    season = ["spring", "winter"]        # breaks it suits; leave out for any
    notes = "Theme parks"

Who travels is read from about-me too: you, your partner (spouse_of) and
your children (child_of), with ages from their birthdays.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

import tomllib

SEASONS = ("thanksgiving", "winter", "february", "spring", "summer", "long weekend", "any")
_CODE = re.compile(r"^[A-Z]{3}$")


@dataclass
class Wish:
    place: str
    airports: List[str] = field(default_factory=list)
    country: str = "US"
    min_days: int = 3
    max_days: int = 10
    seasons: List[str] = field(default_factory=list)  # [] = any
    notes: str = ""
    line: int = 0
    depart: Optional[date] = None  # your own dates (not a school break)
    ret: Optional[date] = None
    flex: int = 0  # days either side worth checking

    @property
    def dated(self) -> bool:
        return self.depart is not None and self.ret is not None

    @property
    def trip_kind(self) -> str:
        return f"trip:{self.place.casefold()}"

    @property
    def flies(self) -> bool:
        return bool(self.airports)

    @property
    def abroad(self) -> bool:
        return self.country.strip().casefold() not in ("", "us", "usa", "united states")

    def suits(self, kind: str, length: int) -> bool:
        if self.dated or kind.startswith("trip:"):
            return kind == self.trip_kind  # a trip with its own dates is only for that wish
        season_ok = not self.seasons or "any" in self.seasons or kind in self.seasons
        return season_ok and length >= self.min_days


@dataclass
class Travellers:
    adults: int = 1
    children: int = 0  # 2 to 11
    infants: int = 0  # under 2, on a lap

    @property
    def seats(self) -> int:
        """Seats bought (infants ride on a lap)."""
        return max(1, self.adults) + self.children

    def text(self) -> str:
        parts = [f"{self.adults} adult{'s' * (self.adults != 1)}"]
        if self.children:
            parts.append(f"{self.children} child{'ren' * (self.children != 1)}")
        if self.infants:
            parts.append(f"{self.infants} infant{'s' * (self.infants != 1)}")
        return ", ".join(parts)


def _list(value: Any) -> List[str]:
    if value in (None, ""):
        return []
    return [str(v).strip() for v in (value if isinstance(value, list) else [value]) if str(v).strip()]


def parse_days(text: Any) -> Tuple[int, int]:
    """'4-7' -> (4, 7); '5' -> (5, 5); '' -> (3, 10)."""
    m = re.match(r"^\s*(\d+)\s*(?:-|to|–)?\s*(\d+)?\s*$", str(text or ""))
    if not m:
        return 3, 10
    low = int(m.group(1))
    return low, max(low, int(m.group(2) or low))


def _about_data(text: Optional[str] = None) -> Dict[str, Any]:
    if text is None:
        from shield.ontology import aboutfile

        try:
            text = aboutfile.read()
        except Exception:  # noqa: BLE001 - no about-me yet
            return {}
    try:
        return tomllib.loads(text or "")
    except tomllib.TOMLDecodeError:
        return {}


def wishes(text: Optional[str] = None) -> List[Wish]:
    out = []
    raw = text
    data = _about_data(raw)
    lines = (raw or "").splitlines() if raw is not None else []
    starts = [i + 1 for i, line in enumerate(lines) if line.strip() == "[[wish]]"]
    for i, entry in enumerate(data.get("wish", []) or []):
        if not isinstance(entry, dict) or not str(entry.get("place", "")).strip():
            continue
        low, high = parse_days(entry.get("days", ""))
        depart, ret = parse_dates(entry.get("dates", ""))
        if depart and ret:
            low = high = (ret - depart).days + 1
        try:
            flex = max(0, min(int(entry.get("flex", 0) or 0), 7))
        except (TypeError, ValueError):
            flex = 0
        out.append(Wish(
            place=str(entry["place"]).strip(),
            airports=[a.upper() for a in _list(entry.get("airport"))],
            country=str(entry.get("country", "US")).strip() or "US",
            min_days=low, max_days=high,
            seasons=[s.casefold() for s in _list(entry.get("season"))],
            notes=str(entry.get("notes", "")),
            line=starts[i] if i < len(starts) else 0,
            depart=depart, ret=ret, flex=flex if depart else 0,
        ))
    return out


_DATES = re.compile(r"^\s*(\d{4}-\d{2}-\d{2})\s*(?:to|-|–|—|until|through)\s*(\d{4}-\d{2}-\d{2})\s*$", re.I)


def parse_dates(value: Any) -> Tuple[Optional[date], Optional[date]]:
    """'2027-03-12 to 2027-03-16' -> (depart, return); anything else -> (None, None)."""
    m = _DATES.match(str(value or ""))
    if not m:
        return None, None
    try:
        a, b = date.fromisoformat(m.group(1)), date.fromisoformat(m.group(2))
    except ValueError:
        return None, None
    return (a, b) if a <= b else (None, None)


def check_wish(entry: Dict[str, Any]) -> List[str]:
    """Problems with one [[wish]] entry (for `shield about check`)."""
    problems = []
    if not str(entry.get("place", "")).strip():
        problems.append("needs a place")
    for code in _list(entry.get("airport")):
        if not _CODE.match(code.upper()):
            problems.append(f"airport {code!r} isn't a 3-letter code like \"MCO\"")
    for season in _list(entry.get("season")):
        if season.casefold() not in SEASONS:
            problems.append(f"season {season!r} isn't one of {', '.join(SEASONS)}")
    if entry.get("days") not in (None, "") and not re.match(r"^\s*\d+\s*(?:-\s*\d+)?\s*$", str(entry["days"])):
        problems.append('days should look like "4-7" or "5"')
    unknown = set(entry) - {"place", "airport", "country", "days", "season", "notes", "dates", "flex"}
    if unknown:
        problems.append(f"unknown keys: {', '.join(sorted(unknown))}")
    if entry.get("dates"):
        depart, ret = parse_dates(entry.get("dates"))
        if not depart:
            problems.append('dates should look like "2027-03-12 to 2027-03-16"')
        elif (ret - depart).days > 30:
            problems.append("dates cover more than a month")
    if entry.get("flex") not in (None, "", 0):
        try:
            if not 0 <= int(entry["flex"]) <= 7:
                raise ValueError
        except (TypeError, ValueError):
            problems.append("flex is how many days either side to check, 0 to 7")
    return problems


def _me_facts(store: Any, attribute: str) -> List[str]:
    me = store.me() if store is not None else None
    return [f.value.strip() for f in store.facts(me, attribute) if f.value.strip()] if me else []


def home_airports(store: Any) -> List[str]:
    return [a.upper() for a in _split(_me_facts(store, "home_airport"))]


def _split(values: List[str]) -> List[str]:
    """"American, United" or "American and United" is two names."""
    out: List[str] = []
    for v in values:
        for part in re.split(r"\s*(?:,|;|/|&|\band\b)\s*", v):
            if part.strip() and part.strip() not in out:
                out.append(part.strip())
    return out


def airlines(store: Any) -> List[str]:
    return _split(_me_facts(store, "preferred_airline"))


def _age(birthday: str, on: date) -> Optional[int]:
    try:
        born = date.fromisoformat(birthday.strip()[:10])
    except ValueError:
        return None
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def travellers(store: Any, on: Optional[date] = None) -> Travellers:
    """You, your partner and your children, counted by age on *on*."""
    on = on or date.today()
    me = store.me() if store is not None else None
    if me is None:
        return Travellers()
    people = {me.id: me}
    for p in store.related(me, "spouse_of") + store.related(me, "parent_of"):
        people[p.id] = p
    for p in store.entities("person"):
        if any(o.id == me.id for o in store.related(p, "child_of")):
            people[p.id] = p
    t = Travellers(adults=0)
    for p in people.values():
        born = next((f.value for f in store.facts(p, "birthday")), "")
        age = _age(born, on) if born else None
        if p.id != me.id and age is not None and age < 2:
            t.infants += 1
        elif p.id != me.id and age is not None and age < 12:
            t.children += 1
        else:
            t.adults += 1
    return t


# ---------------------------------------------------------------------------
# Writing (from `shield plan ...`): small edits to your about-me file
# ---------------------------------------------------------------------------


def _toml_list(values: List[str]) -> str:
    return "[" + ", ".join('"' + v.replace('"', "'") + '"' for v in values) + "]"


def set_me_key(text: str, key: str, values: List[str]) -> str:
    """Set (or replace) `key = [...]` inside [me]; [] removes it."""
    lines = text.splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.strip() == "[me]")
    except StopIteration:
        raise ValueError("Your about-me file has no [me] section: add one first (shield about check).") from None
    end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    body = [line for line in lines[start + 1:end] if not re.match(rf"^\s*{re.escape(key)}\s*=", line)]
    if values:
        body.append(f"{key} = {_toml_list(values)}")
    new = lines[:start + 1] + body + lines[end:]
    return "\n".join(new) + "\n"


def add_wish(text: str, wish: Dict[str, Any]) -> str:
    problems = check_wish(wish)
    if problems:
        raise ValueError("; ".join(problems))
    if any(w.place.casefold() == str(wish["place"]).casefold() for w in wishes(text)):
        raise ValueError(f"{wish['place']} is already on your wishlist.")
    block = ["", "[[wish]]", f'place = "{wish["place"]}"']
    for key in ("airport", "country", "days", "dates", "flex", "season", "notes"):
        value = wish.get(key)
        if value in (None, "", [], 0):
            continue
        if isinstance(value, int):
            block.append(f"{key} = {value}")
            continue
        block.append(f"{key} = {_toml_list(value) if isinstance(value, list) else chr(34) + str(value) + chr(34)}")
    return text.rstrip("\n") + "\n" + "\n".join(block) + "\n"


def remove_wish(text: str, place: str) -> str:
    lines = text.splitlines()
    out, i, removed = [], 0, False
    while i < len(lines):
        if lines[i].strip() == "[[wish]]":
            j = i + 1
            while j < len(lines) and not lines[j].lstrip().startswith("["):
                j += 1
            block = lines[i:j]
            name = next((re.match(r'^\s*place\s*=\s*"(.*)"', b) for b in block if re.match(r"^\s*place\s*=", b)), None)
            if name and name.group(1).casefold() == place.casefold():
                removed = True
                while out and not out[-1].strip():
                    out.pop()
                i = j
                continue
        out.append(lines[i])
        i += 1
    if not removed:
        raise ValueError(f"{place} isn't on your wishlist.")
    return "\n".join(out) + "\n"
