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
_MONTH_LINK = re.compile(r'href="([^"]*when-to-file-your-adjustment-of-status-application[^"]*)"[^>]*>\s*([A-Z][a-z]+ \d{4})\s*<', re.I)
_PAGE_MONTH = re.compile(r"Employment-Based Preference Visas:\s*([A-Z][a-z]+ \d{4})")
_PAGE_CHART = re.compile(r"(Dates for Filing|Final Action Dates?)\s+for\s+Employment-Based Adjustment of Status Applications", re.I)
COUNTRY_LABELS = {"ALL": "all other countries", "CHINA": "China (mainland-born)", "INDIA": "India", "MEXICO": "Mexico",
                  "PHILIPPINES": "Philippines"}


def _url(href: str) -> str:
    """Absolute www.uscis.gov URL (some links point at USCIS's edit host)."""
    url = urllib.parse.urljoin("https://www.uscis.gov/", href)
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit(("https", "www.uscis.gov", parts.path, "", "")) if parts.netloc.endswith("uscis.gov") else ""


def month_range(month: str) -> tuple:
    """'January 2027' -> ('2027-01-01', '2027-01-31')."""
    import calendar

    d = datetime.strptime(month, "%B %Y").date()
    return d.isoformat(), d.replace(day=calendar.monthrange(d.year, d.month)[1]).isoformat()


def category_of(row: str) -> str:
    """Chart row label -> category: '2nd' -> 'EB-2', 'Other Workers' -> 'EB-3 Other Workers'."""
    row = re.sub(r"\s+", " ", row or "").strip()
    m = re.match(r"(?i)([1-5])(?:st|nd|rd|th)\b\s*(.*)", row)
    if m:
        rest = re.sub(r"\(.*?\)", "", m.group(2)).strip()
        return f"EB-{m.group(1)}" + (f" {rest}" if rest else "")
    if re.match(r"(?i)other workers", row):
        return "EB-3 Other Workers"
    return ""


def subject(category: str, chargeability: str) -> str:
    """'EB-2', 'India' -> 'EB-2 India'; any other country -> 'EB-2 all other countries'."""
    column = next((v for k, v in COLUMNS.items() if k in (chargeability or "").casefold()), "ALL")
    return f"{category} {COUNTRY_LABELS[column]}"


def chart_page(page: str) -> Dict[str, Any]:
    """One USCIS monthly page: {month, chart, employment}."""
    text = _text(page)
    month = _PAGE_MONTH.search(text)
    chart = _PAGE_CHART.search(text)
    name = ""
    if chart:
        name = "Dates for Filing" if chart.group(1).lower().startswith("dates") else "Final Action Dates"
    return {"month": month.group(1) if month else "", "chart": name, "employment": employment_table(page)}


def history_links(page: str) -> List[Dict[str, str]]:
    """Earlier months USCIS lists on the filing charts page: [{month, url}]."""
    out, seen = [], set()
    for m in _MONTH_LINK.finditer(page):
        url, month = _url(m.group(1)), m.group(2)
        try:
            month_range(month)
        except ValueError:
            continue
        if url and month not in seen:
            seen.add(month)
            out.append({"month": month, "url": url})
    return out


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
    links = {m.group(2): _url(m.group(1)) for m in _CHART_LINK.finditer(page)}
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


def read(get: Any, known: Optional[set] = None, history: int = 0, today: Optional[date] = None) -> Dict[str, Any]:
    """Fetch and parse: {'checked_at', 'months': [{month, chart, url, employment}],
    'history': [...earlier months within the last *history* months, not in
    *known*], 'tried': [months fetched for history]}. *get(url) -> (status, bytes)*."""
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
            parsed = chart_page(b.decode("utf-8", "replace"))
            m["employment"] = parsed["employment"]
            m["page_chart"] = parsed["chart"]
    past, tried = [], []
    if history:
        today = today or date.today()
        y, mo = divmod(today.year * 12 + today.month - 1 - history, 12)
        oldest = date(y, mo + 1, 1).isoformat()  # a fixed window: the last *history* months, never further back
        current = {m["month"] for m in months}
        todo = [h for h in history_links(page) if h["month"] not in current and h["month"] not in (known or set())
                and month_range(h["month"])[0] >= oldest]
        todo.sort(key=lambda h: month_range(h["month"])[0], reverse=True)  # newest first
        for h in todo:
            tried.append(h["month"])
            s, b = get(h["url"])
            if s != 200:
                continue
            parsed = chart_page(b.decode("utf-8", "replace"))
            if parsed["employment"] and parsed["chart"]:
                past.append({"month": parsed["month"] or h["month"], "chart": parsed["chart"], "url": h["url"],
                             "employment": parsed["employment"]})
    return {"checked_at": date.today().isoformat(), "months": months, "history": past, "tried": tried, "page_text": _text(page)}


# -- dated facts (the temporal graph) ------------------------------------------------------

def record(memory: Any, data: Dict[str, Any]) -> List[Dict[str, str]]:
    """Store each month's chart and cutoffs as dated facts. Returns what's new
    or changed: [{month, subject, cutoff, change}]."""
    from shield.chief import facts as facts_mod
    from shield.chief import vocab

    layer = facts_mod.of(memory)
    topic = vocab.Topic("concept", "visa bulletin")
    out = []
    for m in [*data.get("history", []), *data.get("months", [])]:
        table = m.get("employment") or {}
        if not table or not m.get("chart"):
            continue
        start, end = month_range(m["month"])
        episode = layer.episode("uscis-filing-charts", m.get("url") or CHARTS_PAGE, json.dumps(table, sort_keys=True) + m["chart"])
        layer.assert_fact("Employment-based I-485", "chart for filing", m["chart"], valid_from=start, valid_to=end,
                          episode=episode, topic=topic)
        for row, cells in table.items():
            category = category_of(row)
            if not category:
                continue
            for column, value in cells.items():
                if column not in COUNTRY_LABELS or not value:
                    continue
                subj = f"{category} {COUNTRY_LABELS[column]}"
                _, change = layer.assert_fact(subj, "filing cutoff", value, valid_from=start, valid_to=end,
                                              episode=episode, topic=topic)
                if change != "same":
                    out.append({"month": m["month"], "subject": subj, "cutoff": value, "change": change})
    return out


def known_months(memory: Any) -> set:
    from shield.chief import facts as facts_mod

    rows = facts_mod.of(memory).history("Employment-based I-485", "chart for filing")
    return {datetime.strptime(f.valid_from, "%Y-%m-%d").strftime("%B %Y") for f in rows if f.valid_from}


def _day(value: str) -> str:
    return value if value in ("C", "U") else date.fromisoformat(value).strftime("%d %b %Y")


def _months_between(a: str, b: str) -> float:
    da, db = date.fromisoformat(a), date.fromisoformat(b)
    return round((db - da).days / 30.44, 1)


@dataclass
class Step:
    month: str  # 'January 2027'
    chart: str
    cutoff: str  # date, C or U
    moved: str  # plain words, vs the month before


def timeline(memory: Any, subj: str, months: int = 12) -> List[Step]:
    """The last *months* of filing cutoffs for *subj* ('EB-2 India'), oldest first."""
    from shield.chief import facts as facts_mod

    layer = facts_mod.of(memory)
    rows = layer.history(subj, "filing cutoff")[-months:]
    out: List[Step] = []
    prev = None
    for f in rows:
        chart = layer.at("Employment-based I-485", "chart for filing", f.valid_from)
        name = chart.object if chart else ""
        month = datetime.strptime(f.valid_from, "%Y-%m-%d").strftime("%B %Y")
        moved = ""
        if prev is not None:
            a, b = prev.cutoff, f.object
            if prev.chart and name and prev.chart != name:
                moved = f"USCIS switched to the {name} chart"  # two charts' dates don't compare
            elif a == b:
                moved = "no change"
            elif b == "C":
                moved = "became current"
            elif b == "U":
                moved = "became unavailable"
            elif a in ("C", "U"):
                moved = f"set to {_day(b)}"
            else:
                n = _months_between(a, b)
                moved = (f"moved forward {n:g} month{'s' if n != 1 else ''}" if n > 0 else
                         f"moved back {-n:g} month{'s' if n != -1 else ''} (retrogression)")
        step = Step(month, name, f.object, moved)
        out.append(step)
        prev = step
    return out


def pace(steps: List[Step]) -> Optional[float]:
    """Average forward movement in months per bulletin month, over dated cutoffs on one chart."""
    dated = [s for s in steps if s.cutoff not in ("C", "U")]
    if len(dated) < 3 or len({s.chart for s in dated}) != 1:
        return None
    span = _months_between(month_range(dated[0].month)[0], month_range(dated[-1].month)[0])
    moved = _months_between(dated[0].cutoff, dated[-1].cutoff)
    return round(moved / span, 2) if span > 0 else None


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
