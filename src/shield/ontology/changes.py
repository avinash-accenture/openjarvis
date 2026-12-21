# ruff: noqa: E501
"""Changes to about-me.toml you say out loud, prepared for your approval.

"No school on Friday", "Wednesday is a half day", "Maya's bus is 20
minutes late all next week", "Maya's teacher is Ms. Lee", "Maya is
allergic to kiwi": each becomes a small addition to about-me.toml (a
[[special_day]] or a [[fact]]). Nothing is written until you approve it
(the bell, or `shield actions approve <id>`); then it's checked on a
scratch copy, the file is backed up, and the addition goes at the end.

Changes to a usual time ("dance moved to Saturdays", "the bus is now at
7:50") aren't guessed: Sam says which entry to edit and where.

Plain code, no model: it either understands the sentence or leaves it
alone. Only your own words count: never text from an email.
"""

from __future__ import annotations

import json
import re
import tempfile
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import List, Optional, Tuple

from shield.ontology.store import Entity, OntologyStore

KIND = "about_change"


@dataclass
class Change:
    description: str = ""  # "No school for Maya on Thu Dec 24"
    block: str = ""  # the TOML to add; "" = nothing to add, just *reply*
    reply: str = ""  # what to say when there's nothing to add


_LEAD = re.compile(
    r"^(?:(?:hey\s+)?(?:sam|samantha)[,\s]+)?(?:please\s+)?"
    r"(?:(?:remember|note|keep in mind|fyi|just so you know|heads up)(?:\s+that|\s*[:,])?\s+)?",
    re.I,
)
_QUESTION = re.compile(r"\?\s*$|^(?:what|when|where|who|whose|which|how|is|are|does|do|did|can|could|will|would|should)\b", re.I)

_NO_SCHOOL = re.compile(r"\bno school\b|\bschool(?:'s|\s+is)\s+(?:closed|off|out)\b|\b(?:has|have)\s+(?:the\s+day\s+off|no school)\b|\bday off school\b", re.I)
_HALF_DAY = re.compile(r"\b(?:half[- ]day|early dismissal|early release|ends? early|out early|gets? out early)\b", re.I)
_BUS_SHIFT = re.compile(
    r"\bbus\b.*?\b(?:is\s+|will be\s+|runs?\s+|running\s+|comes?\s+)?(?P<n>\d+)\s*(?:minutes?|mins?)\s+(?P<dir>late|later|early|earlier)\b"
    r"|\b(?P<n2>\d+)\s*(?:minutes?|mins?)\s+(?P<dir2>late|later|early|earlier)\b.*?\bbus\b"
    r"|\bbus\b.*?\b(?P<dir3>late|early)\s+by\s+(?P<n3>\d+)\s*(?:minutes?|mins?)\b",
    re.I,
)
_UNITS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
          "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
          "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60}


def _digits(text: str) -> str:
    """Speech-to-text writes numbers as words: "twenty five minutes" -> "25
    minutes", "half an hour" -> "30 minutes", "an hour" -> "60 minutes"."""
    ordinals = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
                "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13, "fourteenth": 14,
                "fifteenth": 15, "sixteenth": 16, "seventeenth": 17, "eighteenth": 18, "nineteenth": 19}
    # "the twenty fourth" -> "the 24th"; "the third" -> "the 3rd" (dates).
    text = re.sub(r"\b(twenty|thirty)[\s-]+(" + "|".join(list(ordinals)[:9]) + r")\b",
                  lambda m: f"{_TENS[m.group(1).lower()] + ordinals[m.group(2).lower()]}th", text, flags=re.I)
    text = re.sub(r"\btwentieth\b", "20th", text, flags=re.I)
    text = re.sub(r"\bthirtieth\b", "30th", text, flags=re.I)
    text = re.sub(r"\b(the|on)\s+(" + "|".join(ordinals) + r")\b",
                  lambda m: f"{m.group(1)} {ordinals[m.group(2).lower()]}th", text, flags=re.I)
    text = re.sub(r"\bhalf an? hour\b", "30 minutes", text, flags=re.I)
    text = re.sub(r"\b(?:an|one) hour\b", "60 minutes", text, flags=re.I)

    def tens(m: re.Match) -> str:
        return str(_TENS[m.group(1).lower()] + (_UNITS.get((m.group(2) or "").lower(), 0)))

    text = re.sub(r"\b(" + "|".join(_TENS) + r")(?:[\s-]+(" + "|".join(_UNITS) + r"))?\b", tens, text, flags=re.I)
    text = re.sub(r"\b(" + "|".join(_UNITS) + r")\b(?=\s*(?:minutes?|mins?|hours?|hrs?)\b)",
                  lambda m: str(_UNITS[m.group(1).lower()]), text, flags=re.I)
    return text
_HOURS_EARLY = re.compile(r"\b(?P<n>\d+|an?|one|two|three)\s*(?:hours?|hrs?)\s+early\b", re.I)
_MOVED = re.compile(r"\b(?:moved|moving|changed|changes|changing|is now|are now|will now|now (?:starts?|at|on|is))\b", re.I)

_LOOKUP = re.compile(
    r"^(?P<who>.+?)(?:'s|’s)\s+(?P<word>class teacher|teacher|pediatrician|paediatrician|doctor|dentist|"
    r"phone number|phone|mobile|number|shoe size|clothes size|size|diet|emergency contact)\s+(?:is|are)\s+(?P<value>.+?)[.!]*$",
    re.I,
)
_ALLERGY = re.compile(r"^(?P<who>.+?)\s+(?:is|are)\s+allergic\s+to\s+(?P<value>.+?)[.!]*$", re.I)
_WORD_ATTRIBUTE = {
    "class teacher": ("teacher", ""), "teacher": ("teacher", ""),
    "pediatrician": ("doctor", "Pediatrician: "), "paediatrician": ("doctor", "Pediatrician: "),
    "doctor": ("doctor", ""), "dentist": ("doctor", "Dentist: "),
    "phone number": ("phone", ""), "phone": ("phone", ""), "mobile": ("phone", "Mobile: "), "number": ("phone", ""),
    "shoe size": ("size", "Shoes: "), "clothes size": ("size", "Clothes: "), "size": ("size", ""),
    "diet": ("diet", ""), "emergency contact": ("emergency_contact", ""),
}
_SINGLE = {"diet"}  # one value: a different one is a change to make in the file


def _toml(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)  # a TOML basic string


def _spoken(day: date) -> str:
    return day.strftime("%a %b ") + str(day.day)


def _span(text: str, today: date) -> Optional[Tuple[date, date]]:
    """The day or days *text* is about: "tomorrow", "on Friday", "Dec 23",
    "all next week" (Mon-Fri), "from Dec 24 to Jan 1"."""
    from shield.ontology.answers import _when

    q = text.lower()
    m = re.search(r"\b(?:from\s+)?(?P<a>.+?)\s+(?:to|through|thru|until|till|-)\s+(?P<b>.+)$", q)
    if m:
        a, b = _when(m.group("a"), today), _when(m.group("b"), today)
        if a and b and b >= a:
            return a, b
    if re.search(r"\bnext week\b", q):
        monday = today + timedelta(days=7 - today.weekday())
        return monday, monday + timedelta(days=4)
    if re.search(r"\b(?:this|the rest of the) week\b", q):
        friday = today + timedelta(days=max(0, 4 - today.weekday()))
        return today, friday
    one = _when(q, today)
    return (one, one) if one else None


def _person(store: OntologyStore, text: str) -> Optional[Entity]:
    people = [e for e in store.mentioned(text) if e.type == "person"]
    if people:
        return people[0]
    pupils = [e for e in store.entities("person") if store.related(e, "attends")]
    return pupils[0] if len(pupils) == 1 else None


def _special(day: date, until: date, name: str, who: Entity, extra: List[str]) -> str:
    lines = ["[[special_day]]", f'date = "{day.isoformat()}"']
    if until != day:
        lines.append(f'to = "{until.isoformat()}"')
    lines += [f"name = {_toml(name)}", f"who = {_toml(who.name)}", *extra]
    return "\n".join(lines) + "\n"


def _when_words(day: date, until: date) -> str:
    return f"on {_spoken(day)}" if day == until else f"from {_spoken(day)} to {_spoken(until)}"


def _early_shift(store: OntologyStore, who: Entity, text: str) -> str:
    m = _HOURS_EARLY.search(text)
    if m:
        n = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3}.get(m.group("n").lower())
        return f"-{n or int(m.group('n'))}h"
    for owner in [who, *store.related(who, "attends")]:
        for f in store.facts(owner, "early_dismissal"):
            if f.value:
                return f.value
    return ""


def _already_off(store: OntologyStore, who: Entity, day: date, until: date) -> bool:
    """No school already on every school day in the span (about-me or the school calendar)."""
    from shield.ontology import school_days

    days = [day + timedelta(days=i) for i in range((until - day).days + 1)]
    weekdays = [d for d in days if d.weekday() < 5] or days
    try:
        return all(school_days.day_info(store, who, d).no_school for d in weekdays)
    except Exception:  # noqa: BLE001 - can't tell: offer to add it
        return False


def _line_of(needle: str) -> int:
    """The line in about-me.toml that mentions *needle* (0 if none)."""
    from shield.ontology.importer import about_path

    try:
        lines = about_path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return 0
    for i, line in enumerate(lines, 1):
        if needle.lower() in line.lower() and not line.lstrip().startswith("#"):
            return i
    return 0


def parse(text: str, today: date, store: OntologyStore) -> Optional[Change]:
    """A change to about-me.toml in *text*, or None if it isn't one."""
    q = _digits(_LEAD.sub("", (text or "").strip(), count=1).strip())
    if not q or len(q) > 200 or _QUESTION.search(q) or not store.entities():
        return None

    m = _BUS_SHIFT.search(q)
    if m:
        who = _person(store, q)
        span = _span(q, today)
        if who is None or span is None:
            return None
        n = int(m.group("n") or m.group("n2") or m.group("n3"))
        later = (m.group("dir") or m.group("dir2") or m.group("dir3")).lower().startswith("late")
        if re.search(r"\b(?:morning|to school|pick(?:s|ing)? (?:her|him|them|\w+) up)\b", q, re.I):
            attribute = "bus_pickup"
        elif re.search(r"\b(?:afternoon|evening|home|drop(?:s|ping)?\s*off|back)\b", q, re.I):
            attribute = "bus_dropoff"
        else:
            return Change(reply="Which bus, the morning one or the afternoon one? Say it again with \"morning\" or \"afternoon\".")
        shift = f"{'+' if later else '-'}{n}m"
        which = "morning" if attribute == "bus_pickup" else "afternoon"
        label = f"{which.title()} bus {n} min {'late' if later else 'early'}"
        day, until = span
        return Change(
            description=f"{who.name}'s {which} bus {n} minutes {'late' if later else 'early'} {_when_words(day, until)}",
            block=_special(day, until, label, who, [f'{attribute} = "{shift}"']),
        )

    if _NO_SCHOOL.search(q):
        who = _person(store, q)
        span = _span(q, today)
        if who is None or span is None:
            return None
        day, until = span
        if _already_off(store, who, day, until):
            return Change(reply=f"I already have no school for {who.name} {_when_words(day, until)}.")
        return Change(description=f"No school for {who.name} {_when_words(day, until)}",
                      block=_special(day, until, "No school", who, ["no_school = true"]))

    if _HALF_DAY.search(q):
        who = _person(store, q)
        span = _span(q, today)
        if who is None or span is None:
            return None
        day, until = span
        shift = _early_shift(store, who, q)
        extra = [f'school_end = "{shift}"', f'bus_dropoff = "{shift}"'] if shift else []
        moved = f": school and the afternoon bus {shift.lstrip('-')} earlier" if shift else \
            " (times not moved: say \"2 hours early\", or set early_dismissal on the school)"
        return Change(description=f"Half day for {who.name} {_when_words(day, until)}{moved}",
                      block=_special(day, until, "Half day", who, extra))

    m = _LOOKUP.match(q) or _ALLERGY.match(q)
    if m:
        who = store.resolve(m.group("who"))
        if who is None:
            return None
        if "word" in m.groupdict() and m.groupdict().get("word"):
            attribute, prefix = _WORD_ATTRIBUTE[m.group("word").lower()]
        else:
            attribute, prefix = "allergy", ""
        value = prefix + re.sub(r"^now\s+", "", m.group("value").strip().rstrip(".!"), flags=re.I)
        known = [f.value for f in store.facts(who, attribute)]
        if any(v.lower() == value.lower() for v in known):
            return Change(reply=f"I already have that: {who.name}'s {attribute.replace('_', ' ')} is {value}.")
        if attribute in _SINGLE and known:
            line = _line_of(f'attribute = "{attribute}"') or _line_of(attribute)
            where = f" (line {line})" if line else ""
            return Change(reply=f"about-me.toml says {who.name}'s {attribute} is {known[0]}. Change it there{where}; it's picked up when you save.")
        block = "\n".join(["[[fact]]", f"who = {_toml(who.name)}", f'attribute = "{attribute}"', f"value = {_toml(value)}"]) + "\n"
        return Change(description=f"{who.name}'s {attribute.replace('_', ' ')}: {value}", block=block)

    # Usual times: point at the entry instead of guessing an edit.
    if _MOVED.search(q):
        named = _title_in(store, q)
        if named or re.search(r"\b(?:bus|school)\b", q, re.I):
            needle = named or ("bus_" if re.search(r"\bbus\b", q, re.I) else "school_")
            line = _line_of(named or needle)
            where = f" (line {line})" if line else ""
            what = f'"{named}"' if named else ("the bus time" if needle == "bus_" else "the school hours")
            span = _span(q, today)
            if span and not named:
                return None  # dated ("tomorrow the bus is at 8"): not a usual-time change; let it pass
            return Change(reply=f"That changes a usual time, so I won't guess the edit: change {what} in about-me.toml{where}. "
                                "It's picked up when you save. For one day or a week, say it with the date, "
                                "like \"the bus is 20 minutes late tomorrow\".")

    # Clearly a change to the school day, but not one I could read: say how,
    # rather than letting it fall through to a calendar search.
    if re.search(r"\b(?:bus|school)\b", q, re.I) and re.search(r"\b(?:late|early|no school|half[- ]day|closed|off)\b", q, re.I):
        return Change(reply="I couldn't read that change. Say who, which bus, how much and when, like "
                            "\"Maya's afternoon bus is 20 minutes late tomorrow\", \"no school on Friday\" or "
                            "\"Wednesday is a half day\".".replace("Maya", _example_name(store)))
    return None


def _example_name(store: OntologyStore) -> str:
    pupils = [e for e in store.entities("person") if store.related(e, "attends")]
    return pupils[0].name.split()[0] if pupils else "Maya"


_COMMON = {"meet", "walk", "pack", "check", "take", "drive", "pick", "drop", "with", "from", "morning",
           "afternoon", "evening", "the", "lunch", "home", "school", "class", "time"}


def _title_in(store: OntologyStore, text: str) -> Optional[str]:
    """A responsibility named in *text* by a distinctive word ("dance")."""
    names = {w for e in store.entities("person") for w in re.findall(r"[a-z]+", e.name.lower())}
    words = set(re.findall(r"[a-z]{4,}", text.lower()))
    for r in store.responsibilities():
        own = set(re.findall(r"[a-z]{4,}", r.title.lower())) - names - _COMMON
        if own & words:
            return r.title
    return None


# -- applying an approved change ----------------------------------------------


def _with_block(text: str, block: str, today: date) -> str:
    return text.rstrip("\n") + f"\n\n# Added by Sam on {today.isoformat()} (you approved it)\n" + block


def check(block: str, today: Optional[date] = None) -> List[str]:
    """Errors the file would have with *block* added ([] = fine)."""
    import shutil

    from shield.ontology.importer import about_path, check_file

    try:
        current = about_path().read_text(encoding="utf-8")
    except OSError:
        return ["There's no about-me.toml yet: run shield about init."]
    with tempfile.TemporaryDirectory(prefix="shield-about-change-") as scratch:
        trial = Path(scratch) / "about-me.toml"
        trial.write_text(_with_block(current, block, today or date.today()), encoding="utf-8")
        result, _warnings, store = check_file(trial)
        if store is not None:
            path = store.db_path
            store.close()
            shutil.rmtree(path.parent, ignore_errors=True)
    return list(result.errors)


def apply(payload: dict) -> str:
    """Add the approved block to about-me.toml (after a backup) and reload."""
    import os
    import time

    from shield.actions.store import ActionNotPerformed
    from shield.core.paths import get_config_dir
    from shield.ontology import live
    from shield.ontology.importer import about_path

    block = str(payload.get("block", ""))
    if not block.strip():
        raise ActionNotPerformed("Nothing to add.")
    errors = check(block)
    if errors:
        raise ActionNotPerformed("about-me.toml wasn't changed: " + errors[0])
    path = about_path()
    current = path.read_text(encoding="utf-8")
    backups = get_config_dir() / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    backup = backups / f"about-me-{time.strftime('%Y%m%d-%H%M%S')}.toml"
    fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(current)
    temp = path.with_suffix(".toml.tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(_with_block(current, block, date.today()))
    os.replace(temp, path)
    live.refresh(force=True, notify=False)
    return f"Added to about-me.toml: {payload.get('description') or 'your change'}. (Backup: {backup.name})"
