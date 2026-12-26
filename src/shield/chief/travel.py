# ruff: noqa: E501
"""Rules applied to your records: automatic visa revalidation (AVR).

22 CFR 41.112(d): after a trip of 30 days or less only in Canada or Mexico,
a nonimmigrant can come back on an expired US visa stamp if the I-94 is
unexpired (and they return within it), they've kept their status, their
passport is valid, they haven't applied for a new visa while abroad, and
they're not a national of a state sponsor of terrorism. The first three of
those that records can check are checked here; the rest are said.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional

from shield.chief import rules

PLACES = {"canada": "Canada", "mexico": "Mexico"}


def place_of(destination: str) -> str:
    d = (destination or "").casefold()
    return next((key for key in PLACES if key in d), "")


@dataclass
class AVR:
    applies: Optional[bool]  # None: can't tell from records (no I-94 date)
    why_not: List[str] = field(default_factory=list)
    place: str = ""


def _fmt(d: date) -> str:
    return d.strftime("%b %-d, %Y")


def avr(docs: Dict[str, object], start: date, end: date, destination: str) -> AVR:
    """Whether AVR covers coming back from this trip, from what's in records."""
    rule = rules.get("us.avr")
    place = place_of(destination)
    why: List[str] = []
    if not place:
        return AVR(False, ["it only covers trips to Canada or Mexico"], "")
    days = (end - start).days
    if days > int(rule.params.get("max_days", 30)):
        why.append(f"the trip is {days} days and it covers {rule.params.get('max_days', 30)} days or less")
    passport = docs.get("passport")
    if passport is not None and passport.expires_on() is not None and passport.expires_on() < end:
        why.append(f"the passport expires {_fmt(passport.expires_on())}, before the return")
    i94 = docs.get("i94")
    if i94 is None or i94.expires_on() is None:
        return AVR(False if why else None, why, place)
    if i94.expires_on() < end:
        why.append(f"the I-94 ends {_fmt(i94.expires_on())}, before the return")
    return AVR(not why, why, place)


def explain(result: AVR, short: bool = False) -> str:
    """One sentence on why AVR applies, doesn't, or might, plus how far to trust the rule."""
    rule = rules.get("us.avr")
    where = PLACES.get(result.place, "Canada or Mexico")
    trust = rules.status_line("us.avr")
    if result.applies:
        if short:
            return f"automatic visa revalidation lets you come back on it after {where} (30 days or less). {trust}"
        return (f"automatic visa revalidation (22 CFR 41.112(d)) lets you come back on it from {where} if "
                + "; ".join(rule.conditions) + f". {rule.advice} {trust}")
    if result.applies is None:
        return ("automatic visa revalidation may let you come back on it from a Canada or Mexico trip of 30 days or less, "
                "if your I-94 is valid through the return: add your I-94 (shield records add i94) to check. " + trust)
    return f"automatic visa revalidation doesn't cover this trip: {'; '.join(result.why_not)}. {trust}"
