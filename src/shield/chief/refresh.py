# ruff: noqa: E501
"""``shield chief refresh``: read the official sources, check the rules, collect news.

Reads public pages only (through SHIELD's network gate, destination
"official sources"); nothing about you is sent. Which news matters is
decided here on the Mac, from the kinds of documents in records.
"""

from __future__ import annotations

import gzip
import hashlib
import html
import json
import logging
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from shield.chief import rules as rules_mod
from shield.chief.kb import KB, get_kb

logger = logging.getLogger(__name__)

USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) SHIELD/1.0 official-sources-check"
Fetcher = Callable[[str], Tuple[int, bytes]]

#: News words that matter for each kind of document on file (titles and
#: summaries are matched, case ignored).
KIND_TERMS: Dict[str, List[str]] = {
    "us_visa": ["visa revalidation", "automatic revalidation", "nonimmigrant visa", "visa stamp", "visa interview",
                "interview waiver", "visa appointment", "visa bond", "travel ban", "visa integrity fee"],
    "i94": ["i-94", "admission period", "period of admission", "extension of stay"],
    "i797": ["i-129", "premium processing", "change of status", "extension of stay", "h-1b", "specialty occupation"],
    "ead": ["employment authorization", "i-765", "ead"],
    "green_card": ["permanent resident", "green card", "adjustment of status", "i-485", "reentry permit"],
    "passport": ["passport"],
    "canada_visa": ["canada"],
    "eta": ["esta", "electronic travel authorization"],
    "global_entry": ["global entry", "trusted traveler"],
    "drivers_license": ["real id"],
    "state_id": ["real id"],
}
_VISA_CLASS = re.compile(r"\b([a-z])-?(\d{1,2}[a-z]?)\b", re.I)


def fetch(url: str, timeout: float = 30.0) -> Tuple[int, bytes]:
    """GET *url* through the network gate. (status, body)."""
    from shield.security import egress

    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate",
                                                   "Accept": "text/html,application/xml,application/json,*/*"})
    with egress.purpose("official sources"):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - https URLs from sources.toml
                body = response.read()
                encoding = (response.headers.get("Content-Encoding") or "").lower()
                status = response.status
        except urllib.error.HTTPError as exc:
            return exc.code, b""
    if encoding == "gzip":
        body = gzip.decompress(body)
    elif encoding == "deflate":
        body = zlib.decompress(body)
    return status, body


def html_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<!--.*?-->", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw))).strip()


def _ecfr_text(source: Dict[str, Any], get: Fetcher) -> str:
    status, body = get("https://www.ecfr.gov/api/versioner/v1/titles.json")
    if status != 200:
        raise RuntimeError(f"eCFR titles: HTTP {status}")
    titles = json.loads(body)["titles"]
    as_of = next(t["up_to_date_as_of"] for t in titles if int(t["number"]) == int(source["title_number"]))
    url = f"https://www.ecfr.gov/api/versioner/v1/full/{as_of}/title-{source['title_number']}.xml?section={source['section']}"
    status, body = get(url)
    if status != 200:
        raise RuntimeError(f"eCFR section: HTTP {status}")
    return f"[eCFR up to date as of {as_of}] " + html_text(body.decode("utf-8", "replace"))


def _terms(kinds_labels: List[Tuple[str, str]]) -> Set[str]:
    terms: Set[str] = set()
    for kind, label in kinds_labels:
        terms.update(KIND_TERMS.get(kind, []))
        for m in _VISA_CLASS.finditer(label or ""):  # "H-1B visa stamp" -> h-1b
            terms.add(f"{m.group(1)}-{m.group(2)}".lower())
    return terms


def _on_file() -> List[Tuple[str, str]]:
    try:
        from shield.records import store as records_store

        if not records_store.exists():
            return []
        return [(d.kind, d.label) for d in records_store.get_records().documents()]
    except Exception:  # noqa: BLE001
        return []


#: Court and enforcement stories ("charged", "sentenced") aren't news about your rules.
_ENFORCEMENT = re.compile(r"\b(?:charged|indicted|indictment|sentenced|pleads?|pleaded|guilty|convicted|arrested|"
                          r"defendants?|smuggl\w*|fraud\w*|conspiracy|removal court|deport\w*|alien \w+ (?:sentenced|charged))\b", re.I)


def matches(text: str, terms: Set[str]) -> List[str]:
    if _ENFORCEMENT.search(text or ""):
        return []
    low = (text or "").casefold()
    return sorted(t for t in terms if re.search(rf"(?<![\w-]){re.escape(t)}(?![\w-])", low))


def _iso(value: str) -> str:
    """RSS dates ("Tue, 22 Dec 26 14:20:09 -0500") as YYYY-MM-DD, to sort with the Federal Register's."""
    from email.utils import parsedate_to_datetime

    try:
        return parsedate_to_datetime(value.strip()).date().isoformat()
    except (TypeError, ValueError, IndexError):
        return value.strip()[:10]


def _rss_items(body: bytes) -> List[Dict[str, str]]:
    root = ET.fromstring(body)
    items = []
    for it in root.iter("item"):
        items.append({"title": (it.findtext("title") or "").strip(), "url": (it.findtext("link") or "").strip(),
                      "published": _iso(it.findtext("pubDate") or ""),
                      "summary": html_text(it.findtext("description") or "")[:600]})
    return items


def _federal_register(source: Dict[str, Any], get: Fetcher) -> List[Dict[str, str]]:
    params = [("order", "newest"), ("per_page", "40")]
    params += [("conditions[agencies][]", a) for a in source.get("agencies", [])]
    params += [("fields[]", f) for f in ("title", "publication_date", "html_url", "document_number", "type", "abstract")]
    status, body = get(source["url"] + "?" + urllib.parse.urlencode(params))
    if status != 200:
        raise RuntimeError(f"Federal Register: HTTP {status}")
    return [{"title": d.get("title", ""), "url": d.get("html_url", ""), "published": d.get("publication_date", ""),
             "summary": (d.get("abstract") or "")[:600], "kind": d.get("type", ""), "uid": d.get("document_number", "")}
            for d in json.loads(body).get("results", [])]


@dataclass
class Report:
    read: List[str] = field(default_factory=list)
    failed: Dict[str, str] = field(default_factory=dict)
    changed: List[str] = field(default_factory=list)  # pages whose text changed since last time
    rules: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    news_new: List[Dict[str, Any]] = field(default_factory=list)


def refresh(kb: Optional[KB] = None, get: Optional[Fetcher] = None, on_file: Optional[List[Tuple[str, str]]] = None) -> Report:
    kb = kb or get_kb()
    get = get or fetch
    report = Report()
    terms = _terms(on_file if on_file is not None else _on_file())
    for sid, source in rules_mod.sources().items():
        try:
            if source["kind"] == "ecfr":
                text = _ecfr_text(source, get)
            elif source["kind"] == "page":
                status, body = get(source["url"])
                if status != 200 or not body:
                    raise RuntimeError(f"HTTP {status}")
                text = html_text(body.decode("utf-8", "replace"))
            elif source["kind"] == "rss":
                status, body = get(source["url"])
                if status != 200:
                    raise RuntimeError(f"HTTP {status}")
                items = _rss_items(body)
                text = "\n".join(i["title"] for i in items)
                for i in items:
                    hit = matches(f"{i['title']} {i['summary']}", terms)
                    if kb.add_news(f"{sid}:{i['url']}", sid, i["title"], i["url"], i["published"], hit) and hit:
                        report.news_new.append(dict(i, source=sid, matched=hit))
            elif source["kind"] == "federal_register":
                items = _federal_register(source, get)
                text = "\n".join(i["title"] for i in items)
                for i in items:
                    hit = matches(f"{i['title']} {i['summary']}", terms)
                    if kb.add_news(f"{sid}:{i['uid'] or i['url']}", sid, i["title"], i["url"], i["published"], hit) and hit:
                        report.news_new.append(dict(i, source=sid, matched=hit))
            else:
                continue
        except Exception as exc:  # noqa: BLE001 - one source down doesn't stop the rest
            kb.save_snapshot(sid, ok=False, error=f"{type(exc).__name__}: {exc}"[:300])
            report.failed[sid] = f"{type(exc).__name__}: {exc}"[:200]
            continue
        sha = hashlib.sha256(text.encode()).hexdigest()
        before = kb.latest(sid)
        if before is not None and before["sha256"] != sha and source["kind"] in ("ecfr", "page"):
            report.changed.append(sid)
        kb.save_snapshot(sid, ok=True, status=200, sha256=sha, text=text)
        report.read.append(sid)
    texts = {sid: (row["text"] if (row := kb.latest(sid)) is not None else None) for sid in rules_mod.sources()}
    for rule in rules_mod.load().values():
        result = rules_mod.check(rule, texts)
        shas = {c["source"]: (r["sha256"] if (r := kb.latest(c["source"])) is not None else "") for c in rule.citations}
        kb.save_check(rule.id, result["status"], result["missing"], shas)
        report.rules[rule.id] = result
    return report


def notify_news(kb: Optional[KB] = None) -> int:
    """One lock-screen-safe push for news matching your documents (no titles on the lock screen)."""
    kb = kb or get_kb()
    fresh = kb.news(limit=50, matched_only=True, unnotified=True)
    if not fresh:
        return 0
    try:
        from shield.push import devices
        from shield.push.notify import send_all

        n = len(fresh)
        if devices.devices():
            send_all({"title": "Official update", "body": f"{n} official update{'s' if n != 1 else ''} may affect your documents. "
                      "Details: shield chief news", "url": "/", "tag": "chief-news"}, topic="reminders", urgency="normal")
    except Exception:  # noqa: BLE001
        logger.debug("news push failed", exc_info=True)
    kb.mark_notified([n["uid"] for n in fresh])
    return len(fresh)


def daily() -> None:
    """Once a day from SHIELD's background loop, when there are records to
    check against: refresh in its own thread, then one push for news that
    matches your documents. Off with SHIELD_CHIEF_REFRESH=0."""
    import os
    import threading

    if os.environ.get("SHIELD_CHIEF_REFRESH", "1") == "0":
        return
    from shield.records import store as records_store

    if not records_store.exists():
        return

    def run() -> None:
        try:
            refresh()
            notify_news()
        except Exception:  # noqa: BLE001
            logger.exception("Official sources refresh failed")

    threading.Thread(target=run, name="chief-refresh", daemon=True).start()
