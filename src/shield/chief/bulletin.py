# ruff: noqa: E501
"""The Visa Bulletin chart USCIS accepts for green card filings, each month.

Read from uscis.gov (public pages; nothing about you is sent):

- the "Adjustment of Status Filing Charts" page says, for this month and
  next, whether employment-based applicants use the Dates for Filing or the
  Final Action Dates chart, and links USCIS's copy of that chart;
- each chart page has the employment-based table: a cutoff per category
  (1st, 2nd, 3rd...) and country (All, China, India, Mexico, Philippines).

A cutoff is a date, "C" (current: anyone can file) or "U" (unavailable).
Your priority date must be **earlier** than the cutoff (8 CFR 245.1(g)).
"""

from __future__ import annotations

import html
import json
import re
import urllib.parse
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Dict, List, Optional

CHARTS_PAGE = "https://www.uscis.gov/green-card/green-card-processes-and-procedures/visa-availability-priority-dates/adjustment-of-status-filing-charts-from-the-visa-bulletin"
ROWS = {"EB-1": "1st", "EB-2": "2nd", "EB-3": "3rd", "EB-4": "4th"}
COLUMNS = {"china": "CHINA", "india": "INDIA", "mexico": "MEXICO", "philippines": "PHILIPPINES"}
_DESIGNATION = re.compile(r"For all employment-based preference categories, you must use the\s+(Dates for Filing|Final Action Dates) chart in the Department of State Visa Bulletin for\s+([A-Z][a-z]+ \d{4})", re.I)
_CHART_LINK = re.compile(r'href="([^"]+)"[^>]*>\s*USCIS\s+([A-Z][a-z]+ \d{4})\s+Adjustment of Status Filing Charts', re.I)


def _text(raw: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw))).strip()


def cutoff(value: str) -> str:
    """'15JAN15' -> '2015-01-15'; 'C' and 'U' as they are."""
    value = (value or "").strip().upper()
    if value in ("C", "U"):
        return value
    try:
        return datetime.strptime(value, "%d%b%y").date().isoformat()
    except ValueError:
        return ""


def designations(page: str) -> List[Dict[str, str]]:
    """[{month, chart, url}] for this month and next, from the USCIS filing charts page."""
    text = _text(page)
    links = {m.group(2): urllib.parse.urljoin("https://www.uscis.gov/", m.group(1)) for m in _CHART_LINK.finditer(page)}
    out = []
    for m in _DESIGNATION.finditer(text):
        month, chart = m.group(2), m.group(1).title().replace("For", "for")
        if any(d["month"] == month for d in out):
            continue
        out.append({"month": month, "chart": chart, "url": links.get(month, "")})
    return out


def employment_table(page: str) -> Dict[str, Dict[str, str]]:
    """{'2nd': {'ALL': '2026-08-15', 'INDIA': '2015-01-15', ...}, ...} from a USCIS chart page."""
    for table in re.findall(r"(?is)<table\b.*?</table>", page):
        rows = [[_text(c) for c in re.findall(r"(?is)<t[hd]\b.*?</t[hd]>", tr)] for tr in re.findall(r"(?is)<tr\b.*?</tr>", table)]
        if not rows or not rows[0] or not re.search(r"employment", rows[0][0], re.I):
            continue
        header = [h.upper() for h in rows[0][1:]]
        keys = []
        for h in header:
            name = next((v for v in COLUMNS.values() if v in h), "ALL" if "ALL" in h else h)
            keys.append(name)
        out: Dict[str, Dict[str, str]] = {}
        for row in rows[1:]:
            if len(row) < 2:
                continue
            out[row[0].strip()] = {k: cutoff(v) for k, v in zip(keys, row[1:])}
        return out
    return {}


def read(get: Any) -> Dict[str, Any]:
    """Fetch and parse: {'checked_at', 'months': [{month, chart, url, employment}]}. *get(url) -> (status, bytes)*."""
    status, body = get(CHARTS_PAGE)
    if status != 200:
        raise RuntimeError(f"USCIS filing charts: HTTP {status}")
    page = body.decode("utf-8", "replace")
    months = designations(page)
    for m in months:
        if not m["url"]:
            continue
        s, b = get(m["url"])
        if s == 200:
            m["employment"] = employment_table(b.decode("utf-8", "replace"))
    return {"checked_at": date.today().isoformat(), "months": months, "page_text": _text(page)}


@dataclass
class Standing:
    month: str
    chart: str
    cutoff: str  # date, C or U ('' if not found)
    current: Optional[bool]  # None: can't tell
    url: str


def standing(bulletin: Dict[str, Any], category: str, chargeability: str, priority_date: str) -> List[Standing]:
    """Whether *priority_date* may file in each month USCIS has designated."""
    row = ROWS.get(category, "")
    column = next((v for k, v in COLUMNS.items() if k in (chargeability or "").casefold()), "ALL")
    out = []
    for m in bulletin.get("months", []):
        table = m.get("employment") or {}
        value = (table.get(row) or {}).get(column, "")
        if value == "C":
            current: Optional[bool] = True
        elif value == "U" or not value:
            current = False if value == "U" else None
        else:
            current = bool(priority_date) and priority_date < value
            if not priority_date:
                current = None
        out.append(Standing(m["month"], m["chart"], value, current, m.get("url", "")))
    return out


def save(kb: Any, bulletin: Dict[str, Any]) -> None:
    kb.set_meta("bulletin", json.dumps({k: v for k, v in bulletin.items() if k != "page_text"}))


def load(kb: Any) -> Dict[str, Any]:
    raw = kb.meta("bulletin")
    return json.loads(raw) if raw else {}
