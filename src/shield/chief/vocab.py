# ruff: noqa: E501
"""Immigration vocabulary: the topics in a question or an article.

Used for two things:

- the knowledge graph: which forms, visa classes, agencies, countries,
  regulations and concepts a passage talks about;
- what may leave the Mac: a search query is built only from these topic
  names, never from the question's own words, so names, dates, numbers and
  anything else personal can't be in it (see ``outbound.py``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Set

_FORM = re.compile(r"\b(I|DS|N|G|AR|ETA)[-\s]?(\d{2,4}[A-Z]{0,2})\b", re.I)
_CLASS = re.compile(r"\b(EB|H|L|F|J|O|E|B|M|P|R|K|TN|TD|O)[-\s]?(\d{1,2}[A-Z]?)\b(?!-)", re.I)
_CLASS_WORDS = re.compile(r"\b(TN|TD)\b(?:\s+(?:status|visa))", re.I)
_CFR = re.compile(r"\b(8|22)\s*C\.?F\.?R\.?\s*(?:§+\s*)?(\d{1,3}(?:\.\d{1,4})?)", re.I)
_INA = re.compile(r"\bINA\s*(?:§+\s*)?(\d{3}(?:\([a-z0-9]{1,4}\)){0,4})", re.I)

AGENCIES = {
    "uscis": "USCIS", "citizenship and immigration services": "USCIS",
    "cbp": "CBP", "customs and border protection": "CBP",
    "dhs": "DHS", "homeland security": "DHS",
    "department of state": "Department of State", "state department": "Department of State",
    "ice": "ICE", "department of labor": "Department of Labor", "dol": "Department of Labor",
    "ircc": "IRCC", "immigration, refugees and citizenship canada": "IRCC",
    "cbsa": "CBSA", "national visa center": "National Visa Center", "nvc": "National Visa Center",
}
CONCEPTS = [
    "automatic visa revalidation", "visa revalidation", "revalidation", "visa stamp", "visa stamping", "visa interview", "interview waiver",
    "dropbox", "premium processing", "change of status", "extension of stay", "maintenance of status", "grace period",
    "cap-exempt", "h-1b cap", "h-1b registration", "h-1b lottery", "travel ban", "presidential proclamation",
    "advance parole", "reentry permit", "re-entry permit", "adjustment of status", "priority date", "visa bulletin",
    "green card", "permanent resident", "employment authorization", "work permit", "ead", "work authorization", "automatic extension", "biometrics",
    "request for evidence", "consular processing", "port of entry", "visitor visa", "electronic travel authorization",
    "eta", "esta", "visa waiver program", "visa bond", "visa integrity fee", "public charge", "layoff", "portability",
    "ac21", "labor certification", "perm", "prevailing wage", "specialty occupation", "dependent spouse", "h-4 ead",
    "opt", "stem opt", "cpt", "sevis", "naturalization", "citizenship", "asylum", "parole", "tps",
    "laid off", "lose my job", "lost my job", "h-1b transfer", "change employers", "change jobs", "switch jobs",
    "new employer", "supplement j", "job portability", "dates for filing", "final action date", "final action dates",
    "documents", "checklist", "medical exam", "civil surgeon", "birth certificate", "marriage certificate",
    "admission period", "period of admission", "authorized stay", "overstay", "unlawful presence", "passport validity",
    "six-month rule", "contiguous territory", "adjacent islands", "third-country national", "visa appointment",
    "nonimmigrant visa", "immigrant visa", "dual intent", "filing fee", "fee rule", "fees", "fee", "processing times",
    "travel abroad", "travel outside", "leave the us", "leave the country", "leaving the country", "international travel", "combo card",
    "travel", "traveling", "travelling",
]
COUNTRIES = [
    "canada", "mexico", "india", "china", "philippines", "united kingdom", "uk", "ireland", "germany", "france", "japan",
    "south korea", "korea", "australia", "new zealand", "brazil", "pakistan", "bangladesh", "sri lanka", "nepal",
    "vietnam", "nigeria", "united arab emirates", "uae", "singapore", "italy", "spain", "netherlands", "israel",
    "taiwan", "thailand", "indonesia", "malaysia", "colombia", "venezuela", "cuba", "iran", "syria", "north korea",
    "bahamas", "bermuda", "caribbean", "europe", "schengen",
]
_WORDS = re.compile(r"\b(" + "|".join(sorted((re.escape(w) for w in CONCEPTS + COUNTRIES + list(AGENCIES)), key=len, reverse=True)) + r")\b", re.I)
_SIGNAL = re.compile(r"\b(?:visas?|immigration|immigrant|nonimmigrant|uscis|green card|i-?94|i-?797|h-?1b|h-?4|ead|"
                     r"work permit|status|petition|consulate|embassy|port of entry|border|stamp(?:ing)?|re-?entry|"
                     r"citizenship|naturali[sz]ation|eta|esta|revalidation|asylum|parole|priority date|i-?485|i-?140|"
                     r"visa bulletin|grace period|laid off|layoff|adjustment of status)\b", re.I)
_COUNTRY_NAME = {"uk": "United Kingdom", "uae": "United Arab Emirates", "korea": "South Korea"}


@dataclass(frozen=True)
class Topic:
    kind: str  # form | class | agency | country | regulation | concept
    name: str


def _concept(word: str) -> str:
    w = word.casefold()
    return {"re-entry permit": "reentry permit", "work permit": "employment authorization", "visa stamping": "visa stamp",
            "eta": "electronic travel authorization", "period of admission": "admission period",
            "ead": "employment authorization",
            "laid off": "layoff", "lose my job": "layoff", "lost my job": "layoff",
            "change employers": "h-1b transfer", "change jobs": "h-1b transfer", "switch jobs": "h-1b transfer",
            "new employer": "h-1b transfer", "job portability": "portability", "final action dates": "final action date",
            "checklist": "documents", "civil surgeon": "medical exam", "work authorization": "employment authorization",
            "travel outside": "travel abroad", "leave the us": "travel abroad", "leave the country": "travel abroad",
            "leaving the country": "travel abroad", "international travel": "travel abroad", "travel": "travel abroad", "traveling": "travel abroad", "travelling": "travel abroad", "combo card": "advance parole",
            "visa revalidation": "automatic visa revalidation", "revalidation": "automatic visa revalidation", "fee": "fees", "filing fee": "fees", "fee rule": "fees"}.get(w, w)


def topics(text: str) -> List[Topic]:
    """Every topic in *text*, in order of first appearance, no repeats."""
    found: List[tuple] = []
    t = text or ""
    for m in _FORM.finditer(t):
        found.append((m.start(), Topic("form", f"{m.group(1).upper()}-{m.group(2).upper()}")))
    taken = [(m.start(), m.end()) for m in _FORM.finditer(t)]
    for m in _CLASS.finditer(t):
        if any(a <= m.start() < b for a, b in taken):
            continue
        letter, num = m.group(1).upper(), m.group(2).upper()
        if letter in ("E", "B", "M", "R", "P", "O", "K", "J", "F", "L", "H") and not re.fullmatch(r"\d{1,2}[A-Z]?", num):
            continue
        if letter == "B" and num not in ("1", "2"):
            continue
        found.append((m.start(), Topic("class", f"{letter}-{num}")))
    for m in _CLASS_WORDS.finditer(t):
        found.append((m.start(), Topic("class", m.group(1).upper())))
    for m in _CFR.finditer(t):
        found.append((m.start(), Topic("regulation", f"{m.group(1)} CFR {m.group(2)}")))
    for m in _INA.finditer(t):
        found.append((m.start(), Topic("regulation", f"INA {m.group(1)}")))
    for m in _WORDS.finditer(t):
        w = m.group(1).casefold()
        if w in AGENCIES:
            if w in ("ice", "dol", "nvc", "eta") and not m.group(1).isupper():
                continue  # "ice", "eta" as ordinary words
            found.append((m.start(), Topic("agency", AGENCIES[w])))
        elif w in COUNTRIES:
            found.append((m.start(), Topic("country", _COUNTRY_NAME.get(w, w.title()))))
        else:
            if w == "eta" and not m.group(1).isupper():
                continue
            found.append((m.start(), Topic("concept", _concept(w))))
    seen: Set[Topic] = set()
    out: List[Topic] = []
    for _, topic in sorted(found, key=lambda x: x[0]):
        if topic not in seen:
            seen.add(topic)
            out.append(topic)
    return out


_ELSEWHERE = re.compile(r"\b(?:e-?mails?|inbox|calendar|remind(?:er)?|note|shopping|grocery|list)\b", re.I)


def is_immigration(text: str) -> bool:
    """A question for the Chief of Staff (not mail or reminders about it)."""
    t = text or ""
    if _ELSEWHERE.search(t):
        return False
    kinds = {x.kind for x in topics(t)}
    return bool(kinds & {"form", "class", "regulation"}) or bool(_SIGNAL.search(t)) or (
        "concept" in kinds and "country" in kinds)
