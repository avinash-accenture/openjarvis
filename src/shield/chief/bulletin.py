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

Final Action Dates (when a visa number, and so an approval, can be given)
come from the Department of State's monthly Visa Bulletin on
travel.state.gov. In months when USCIS designates the Final Action chart,
USCIS's own page already carries it. If the State Department's page can't be
read, nothing is guessed: the month shows as not read.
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
DOS_BULLETIN = "https://travel.state.gov/content/travel/en/legal/visa-law0/visa-bulletin/{fy}/visa-bulletin-for-{month}-{year}.html"
FINAL = "Final Action Dates"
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


def dos_url(month: str) -> str:
    """The State Department's bulletin for 'January 2027' (filed under the US
    government's fiscal year, which starts in October)."""
    start = date.fromisoformat(month_range(month)[0])
    fy = start.year + 1 if start.month >= 10 else start.year
    return DOS_BULLETIN.format(fy=fy, month=start.strftime("%B").lower(), year=start.year)


_SEC_FINAL = re.compile(r"final\W+action\W+dates?\W+for\W+employment\W*based", re.I)
_SEC_FILING = re.compile(r"dates?\W+for\W+filing\W+(?:of\W+)?employment\W*based", re.I)
_SEC_FAMILY = re.compile(r"family\W*sponsored", re.I)
_DATA_ROW = re.compile(r"(?i)^\s*(?:[1-5](?:st|nd|rd|th)\b|other\s+workers|certain\s+religious)")


def _tables(page: str) -> List[Dict[str, Any]]:
    """Every <table> with the text since the previous one (where headings sit)."""
    out, last = [], 0
    for m in re.finditer(r"(?is)<table\b.*?</table>", page):
        rows = [[_text(c) for c in re.findall(r"(?is)<t[hd]\b.*?</t[hd]>", tr)] for tr in re.findall(r"(?is)<tr\b.*?</tr>", m.group(0))]
        out.append({"before": _text(re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", page[last:m.start()])), "rows": [r for r in rows if r]})
        last = m.end()
    return out


def _section(before: str) -> str:
    """Which chart the text before a table introduces: the heading nearest the table wins."""
    found = [(m.group(0).upper() == m.group(0), m.end(), name)
             for name, rx in (("final", _SEC_FINAL), ("filing", _SEC_FILING), ("family", _SEC_FAMILY)) for m in rx.finditer(before)]
    caps = [f for f in found if f[0]]  # the bulletin's headings are in capitals; sentences mentioning a chart aren't headings
    pick = caps or found
    return max(pick)[2] if pick else ""


def cutoff_table(rows: List[List[str]]) -> Dict[str, Dict[str, str]]:
    """{'2nd': {'ALL': ..., 'INDIA': ...}} from a chart's rows, whatever the
    header looks like: the header is the row naming the countries."""
    header = next((r for r in rows if any("INDIA" in c.upper() for c in r)), None)
    data = [r for r in rows if r and _DATA_ROW.match(r[0])]
    if header is None or not data:
        return {}
    width = max(len(r) for r in data) - 1
    cols = header[-width:] if len(header) >= width else header
    keys = [next((v for v in COLUMNS.values() if v in h.upper()), "ALL" if "ALL" in h.upper() else h.upper()) for h in cols]
    return {r[0].strip(): {k: cutoff(v) for k, v in zip(keys, r[1:])} for r in data}


def final_action_table(page: str, month: str = "") -> Dict[str, Dict[str, str]]:
    """The employment-based Final Action Dates table from a State Department
    bulletin page ({} if it isn't there or the page is for another month).
    The table is the one under the "Final Action Dates for Employment-Based"
    heading; if the page has no readable headings, the first of the two
    employment tables (the bulletin always prints Final Action first)."""
    if month and month.casefold() not in _text(page).casefold():
        return {}
    tables = []
    section = ""
    for t in _tables(page):
        section = _section(t["before"]) or section
        table = cutoff_table(t["rows"])
        if table and any(category_of(r) for r in table) and "family" not in section:
            tables.append((section, table))
    final = [t for sec, t in tables if sec == "final"]
    if final:
        return final[0]
    if len(tables) == 2 and not any(sec for sec, _ in tables):
        return tables[0][1]
    return {}


def describe_page(page: str) -> List[str]:
    """What a saved bulletin page holds, for when it can't be read: the month
    line and each table's heading and first row. Public bulletin text only."""
    m = _DOS_MONTH.search(_text(page))
    found = m.group(0) if m else 'no "Visa Bulletin For <month>" line'
    lines = [f"Page: {found}; {len(page):,} characters."]
    for i, t in enumerate(_tables(page), 1):
        head = t["before"][-90:]
        first = " | ".join(c[:18] for c in (t["rows"][0] if t["rows"] else [])[:7])
        labels = ", ".join(r[0][:14] for r in t["rows"][1:6] if r)
        lines.append(f"Table {i} ({len(t['rows'])} rows) after: …{head}")
        lines.append(f"  first row: {first}")
        lines.append(f"  row labels: {labels}")
    if len(lines) == 1:
        lines.append("No tables in this file: it may be the page Safari showed before the bulletin loaded, or a different format.")
    return lines


def _final_action(get: Any, m: Dict[str, Any], known: Optional[Dict[str, Any]] = None, today: Optional[date] = None) -> None:
    """Fill m['final_action'] (and where it came from) for one designated month.
    A month already read (or imported) is reused: travel.state.gov is asked
    once per month, and a page that refused is retried once a day at most."""
    if known and known.get("final_status") == "read" and known.get("final_action"):
        m.update({k: known[k] for k in ("final_action", "final_source", "final_status", "final_imported") if k in known})
        return
    today = today or date.today()
    if known and str(known.get("final_status", "")).startswith("not reachable") and known.get("final_tried") == today.isoformat():
        m.update(final_action={}, final_source=known.get("final_source", ""), final_status=known["final_status"],
                 final_tried=known["final_tried"])
        return
    if m.get("chart") == FINAL and m.get("employment"):
        m.update(final_action=m["employment"], final_source=m.get("url", ""), final_status="read")
        return
    url = dos_url(m["month"])
    try:
        status, body = get(url)
    except Exception:  # noqa: BLE001 - the filing chart is still good
        status, body = 0, b""
    table = final_action_table(body.decode("utf-8", "replace"), m["month"]) if status == 200 else {}
    m.update(final_action=table, final_source=url, final_tried=today.isoformat(),
             final_status="read" if table else ("unreadable" if status == 200 else f"not reachable (HTTP {status or 'error'})"))


def read(get: Any, known: Optional[set] = None, history: int = 0, today: Optional[date] = None,
         previous: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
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
    before = {m["month"]: m for m in (previous or {}).get("months", [])}
    for m in months:
        _final_action(get, m, before.get(m["month"]), today)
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
        final = table if m["chart"] == FINAL else (m.get("final_action") or {})
        if final:
            ep = episode if m["chart"] == FINAL else None
            record_final(memory, m["month"], final, m.get("final_source") or dos_url(m["month"]), episode=ep)
    return out


def record_final(memory: Any, month: str, table: Dict[str, Dict[str, str]], url: str, episode: Optional[int] = None) -> int:
    """Store one month's Final Action Dates as 'final action cutoff' facts. Returns new or changed."""
    from shield.chief import facts as facts_mod
    from shield.chief import vocab

    layer = facts_mod.of(memory)
    topic = vocab.Topic("concept", "visa bulletin")
    start, end = month_range(month)
    ep = episode if episode is not None else layer.episode("dos-visa-bulletin", url, json.dumps(table, sort_keys=True) + month)
    n = 0
    for row, cells in table.items():
        category = category_of(row)
        for column, value in (cells.items() if category else ()):
            if column in COUNTRY_LABELS and value:
                _, change = layer.assert_fact(f"{category} {COUNTRY_LABELS[column]}", "final action cutoff", value,
                                              valid_from=start, valid_to=end, episode=ep, topic=topic)
                n += change != "same"
    return n


_DOS_MONTH = re.compile(r"Visa Bulletin\s+For\s+([A-Z][a-z]+)\s+(\d{4})", re.I)


def saved_page(raw: bytes) -> str:
    """The HTML of a bulletin page you saved in Safari: Page Source (.html) or
    a Web Archive (.webarchive, a property list holding the page)."""
    if raw[:8] == b"bplist00":
        import plistlib

        archive = plistlib.loads(raw)
        main = archive.get("WebMainResource") or {}
        data = main.get("WebResourceData") or b""
        return data.decode(main.get("WebResourceTextEncodingName") or "utf-8", "replace")
    return raw.decode("utf-8", "replace")


def import_final(memory: Any, kb: Any, raw: bytes, month: str = "", name: str = "") -> Dict[str, Any]:
    """Read the Final Action Dates from a State Department bulletin page you
    saved yourself (travel.state.gov turns away automated requests). Nothing
    is fetched. Returns {month, table, added}. Raises ValueError if the file
    isn't that month's bulletin."""
    page = saved_page(raw)
    if not month:
        found = _DOS_MONTH.search(_text(page))
        if not found:
            raise ValueError("This doesn't look like a State Department Visa Bulletin page (no \"Visa Bulletin For <month>\").")
        month = f"{found.group(1).title()} {found.group(2)}"
    table = final_action_table(page, month)
    if not table:
        raise ValueError(f"Couldn't find the employment-based Final Action Dates table for {month} in this file.")
    url = dos_url(month)
    added = record_final(memory, month, table, url)
    data = load(kb)
    for m in data.get("months", []):
        if m.get("month") == month:
            m.update(final_action=table, final_source=url, final_status="read", final_imported=name or "a saved page")
    if data:
        save(kb, data)
    return {"month": month, "table": table, "added": added}


def backfill_final(memory: Any) -> int:
    """Months already stored from USCIS pages that designated the Final Action
    chart hold Final Action Dates: record them as such (from history read
    before Final Action facts existed). Idempotent. Returns facts added."""
    from shield.chief import facts as facts_mod
    from shield.chief import vocab

    layer = facts_mod.of(memory)
    conn = layer._conn
    rows = conn.execute(
        "SELECT f.subject, f.object, f.valid_from, f.valid_to, f.episode_id FROM facts f "
        "JOIN facts c ON c.subject = 'Employment-based I-485' AND c.predicate = 'chart for filing' "
        "AND c.valid_from = f.valid_from AND c.object = ? AND c.invalidated_at = '' "
        "WHERE f.predicate = 'filing cutoff' AND f.invalidated_at = ''", (FINAL,)).fetchall()
    topic = vocab.Topic("concept", "visa bulletin")
    added = 0
    for r in rows:
        _, change = layer.assert_fact(r["subject"], "final action cutoff", r["object"], valid_from=r["valid_from"],
                                      valid_to=r["valid_to"], episode=r["episode_id"], topic=topic)
        added += change != "same"
    return added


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


def timeline(memory: Any, subj: str, months: int = 12, final: bool = False) -> List[Step]:
    """The last *months* of filing cutoffs for *subj* ('EB-2 India'), oldest
    first; with *final*, the Final Action Dates cutoffs instead."""
    from shield.chief import facts as facts_mod

    layer = facts_mod.of(memory)
    rows = layer.history(subj, "final action cutoff" if final else "filing cutoff")[-months:]
    out: List[Step] = []
    prev = None
    for f in rows:
        chart = None if final else layer.at("Employment-based I-485", "chart for filing", f.valid_from)
        name = FINAL if final else (chart.object if chart else "")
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
        if moved and not moved.startswith("USCIS switched") and prev is not None and prev.month != _month_before(month):
            moved += f" since {prev.month}"  # months between weren't read (e.g. no Final Action Dates for them)
        step = Step(month, name, f.object, moved)
        out.append(step)
        prev = step
    return out


def _month_before(month: str) -> str:
    start = date.fromisoformat(month_range(month)[0])
    y, m = (start.year, start.month - 1) if start.month > 1 else (start.year - 1, 12)
    return date(y, m, 1).strftime("%B %Y")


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
    final_cutoff: str = ""  # Final Action Dates: when approval can happen ('' if not read)
    final_current: Optional[bool] = None
    final_status: str = ""  # read | unreadable | not reachable (...)


def _is_current(value: str, priority_date: str) -> Optional[bool]:
    if value == "C":
        return True
    if value == "U":
        return False
    if not value or not priority_date:
        return None
    return priority_date < value


def standing(bulletin: Dict[str, Any], category: str, chargeability: str, priority_date: str) -> List[Standing]:
    """Whether *priority_date* may file in each month USCIS has designated."""
    row = ROWS.get(category, "")
    column = next((v for k, v in COLUMNS.items() if k in (chargeability or "").casefold()), "ALL")
    out = []
    for m in bulletin.get("months", []):
        table = m.get("employment") or {}
        value = (table.get(row) or {}).get(column, "")
        final = m.get("final_action") or (table if m.get("chart") == FINAL else {})
        fvalue = (final.get(row) or {}).get(column, "")
        status = m.get("final_status") or ("read" if final else "")
        out.append(Standing(m["month"], m["chart"], value, _is_current(value, priority_date), m.get("url", ""),
                            fvalue, _is_current(fvalue, priority_date), status))
    return out


def save(kb: Any, bulletin: Dict[str, Any]) -> None:
    kb.set_meta("bulletin", json.dumps({k: v for k, v in bulletin.items() if k != "page_text"}))


def load(kb: Any) -> Dict[str, Any]:
    raw = kb.meta("bulletin")
    return json.loads(raw) if raw else {}
