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
import time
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
                          r"defendants?|smuggl\w*|fraud\w*|conspiracy|removal court|deport\w*|criminals?|denaturali[sz]\w*|strip citizenship|"
                          r"operations?|raids?|alien \w+ (?:sentenced|charged))\b", re.I)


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
    params += [("fields[]", f) for f in ("title", "publication_date", "html_url", "document_number", "type", "abstract", "raw_text_url")]
    status, body = get(source["url"] + "?" + urllib.parse.urlencode(params))
    if status != 200:
        raise RuntimeError(f"Federal Register: HTTP {status}")
    return [{"title": d.get("title", ""), "url": d.get("html_url", ""), "published": d.get("publication_date", ""),
             "summary": (d.get("abstract") or "")[:600], "kind": d.get("type", ""), "uid": d.get("document_number", ""),
             "text_url": d.get("raw_text_url") or ""}
            for d in json.loads(body).get("results", [])]


@dataclass
class Report:
    read: List[str] = field(default_factory=list)
    failed: Dict[str, str] = field(default_factory=dict)
    changed: List[str] = field(default_factory=list)  # pages whose text changed since last time
    rules: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    news_new: List[Dict[str, Any]] = field(default_factory=list)
    learned: int = 0  # passages added to the Chief of Staff's memory
    bulletin: List[Dict[str, str]] = field(default_factory=list)  # new or changed Visa Bulletin facts


def refresh(kb: Optional[KB] = None, get: Optional[Fetcher] = None, on_file: Optional[List[Tuple[str, str]]] = None,
            learn: bool = True, max_articles: int = 10) -> Report:
    kb = kb or get_kb()
    raw_get = get or fetch

    def get(url: str) -> Tuple[int, bytes]:  # every request is logged: shield chief outbound
        kb.log_outbound("daily refresh", url)
        return raw_get(url)

    report = Report()
    articles: List[Dict[str, Any]] = []
    terms = _terms(on_file if on_file is not None else _on_file())
    for sid, source in rules_mod.sources().items():
        try:
            if source["kind"] == "ecfr":
                text = _ecfr_text(source, get)
            elif source["kind"] == "filing_charts":
                text, report.bulletin = check_bulletin(kb, get)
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
                    if kb.add_news(f"{sid}:{i['url']}", sid, i["title"], i["url"], i["published"], hit):
                        articles.append(dict(i, source=sid, publisher=source["publisher"]))
                        if hit:
                            report.news_new.append(dict(i, source=sid, matched=hit))
            elif source["kind"] == "federal_register":
                items = _federal_register(source, get)
                text = "\n".join(i["title"] for i in items)
                for i in items:
                    hit = matches(f"{i['title']} {i['summary']}", terms)
                    if kb.add_news(f"{sid}:{i['uid'] or i['url']}", sid, i["title"], i["url"], i["published"], hit):
                        articles.append(dict(i, source=sid, publisher="Federal Register"))
                        if hit:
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
        _rule_fact(rule, result["status"])
    if learn:
        try:
            report.learned = learn_into_memory(kb, raw_get, articles, max_articles)
        except Exception:  # noqa: BLE001 - the rules and news above still count
            logger.exception("Learning into the Chief of Staff's memory failed")
    return report


HISTORY_MONTHS = 36  # Visa Bulletin months read back on the first run (then only new ones)
BULLETIN_EVERY = 6 * 3600  # seconds between Visa Bulletin checks


def check_bulletin(kb: KB, get: Fetcher) -> Tuple[str, List[Dict[str, str]]]:
    """Read the USCIS filing charts (and months not yet in memory), store them
    as dated facts, and send the alerts. Returns (page text, new or changed facts)."""
    from datetime import date

    from shield.chief import bulletin
    from shield.chief.memory import get_memory

    mem = get_memory()
    tried = set(json.loads(kb.meta("bulletin_history_tried") or "[]"))  # read once, even if a page didn't parse
    data = bulletin.read(get, known=bulletin.known_months(mem) | tried, history=HISTORY_MONTHS, previous=bulletin.load(kb))
    if data.get("tried"):
        kb.set_meta("bulletin_history_tried", json.dumps(sorted(tried | set(data["tried"]))))
    text = data.pop("page_text", "")
    if data.get("months"):
        bulletin.save(kb, data)
    changes = bulletin.record(mem, data)
    if not kb.meta("bulletin_final_backfill"):
        kb.set_meta("bulletin_final_backfill", str(bulletin.backfill_final(mem)))
    kb.set_meta("bulletin_checked_at", str(int(time.time())))
    try:
        from shield.chief.i485 import notify_if_current, notify_movement

        notify_if_current(date.today(), kb)
        notify_movement(changes, date.today(), kb, mem)
    except Exception:  # noqa: BLE001 - the facts above are kept
        logger.exception("Visa Bulletin alerts failed")
    return text, changes


def bulletin_tick() -> None:
    """From SHIELD's background loop: re-read the Visa Bulletin charts every
    6 hours (a new month is noticed within hours of USCIS posting it)."""
    import os
    import threading

    if os.environ.get("SHIELD_CHIEF_REFRESH", "1") == "0":
        return
    from shield.chief.i485 import petitions
    from shield.chief.kb import exists as kb_exists

    if not kb_exists() or not petitions():
        return
    kb = get_kb()
    last = int(kb.meta("bulletin_checked_at") or 0)
    if time.time() - last < BULLETIN_EVERY:
        return
    kb.set_meta("bulletin_checked_at", str(int(time.time())))  # one run at a time

    def run() -> None:
        def get(url: str) -> Tuple[int, bytes]:
            kb.log_outbound("bulletin check", url)
            return fetch(url)

        try:
            check_bulletin(kb, get)
        except Exception:  # noqa: BLE001
            logger.exception("Visa Bulletin check failed")

    threading.Thread(target=run, name="chief-bulletin", daemon=True).start()


def _rule_fact(rule: Any, status: str) -> None:
    """A checked rule's state as a dated fact: when its official text changes, the history shows it."""
    if status not in ("verified", "changed"):
        return
    try:
        from shield.chief import facts as facts_mod
        from shield.chief import vocab
        from shield.chief.memory import get_memory

        topics = vocab.topics(rule.title + " " + " ".join(rule.conditions[:1]))
        facts_mod.of(get_memory()).assert_fact(rule.title, "official text", "matches the checked rule" if status == "verified"
                                               else "changed: re-check needed", topic=topics[0] if topics else None)
    except Exception:  # noqa: BLE001
        logger.debug("rule fact not recorded", exc_info=True)


def excerpt(source_id: str, text: str, window: int = 2500) -> str:
    """A long regulation (8 CFR 214.2 is ~700,000 characters) learned as the
    parts around the wording the rules cite; short pages whole."""
    from shield.chief.memory import MAX_TEXT

    if len(text) <= MAX_TEXT:
        return text
    text = re.sub(r"\s+", " ", text)
    low = text.casefold()  # same length as text for the official pages' characters
    spans = []
    for rule in rules_mod.load().values():
        for c in rule.citations:
            if c["source"] != source_id:
                continue
            for anchor in c.get("anchors", []):
                i = low.find(rules_mod.normalise(anchor))
                if i >= 0:
                    spans.append((max(0, i - window), min(len(text), i + len(anchor) + window)))
    if not spans:
        return text[:MAX_TEXT]
    spans.sort()
    merged = [list(spans[0])]
    for a, b in spans[1:]:
        if a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return " … ".join(text[a:b] for a, b in merged)[:MAX_TEXT]


def learn_into_memory(kb: KB, get: Fetcher, articles: List[Dict[str, Any]], max_articles: int = 10) -> int:
    """Keep the memory current: the rule sources (from the snapshots just
    read) and new immigration articles (official pages only)."""
    from shield.chief import search, vocab
    from shield.chief.memory import get_memory

    mem = get_memory()
    learned = 0
    for sid, source in rules_mod.sources().items():
        row = kb.latest(sid)
        if row is not None and source["kind"] in ("ecfr", "page"):
            learned += mem.learn(source["url"], excerpt(sid, row["text"]), source=sid, publisher=source["publisher"], title=source["title"])
    taken = 0
    if not mem.stats()["pages"] or len(mem.pages(60)) < 20:
        max_articles = max(max_articles, 40)  # first runs: learn a backlog
    mine = {(n["source"], n["url"]) for n in kb.news(limit=500, matched_only=True)}
    articles = sorted(articles, key=lambda a: (a["source"], a.get("url")) not in mine)  # yours first, then feed order (newest)
    for item in articles:
        if taken >= max_articles:
            break
        about = f"{item['title']} {item.get('summary', '')}"
        if _ENFORCEMENT.search(about) or not vocab.is_immigration(about) or not item.get("url") or mem.has(item["url"]):
            continue
        taken += 1
        try:
            if item["source"] == "federal-register":
                text = ""
                if item.get("text_url") and search.allowed(item["text_url"]):
                    try:
                        text = html_text(search._get(get, item["text_url"], "official page").decode("utf-8", "replace"))
                    except Exception:  # noqa: BLE001
                        text = ""
                text = text if len(text) > 500 else f"{item['title']}. {item.get('summary', '')}"
                learned += mem.learn(item["url"], text, source=item["source"], publisher="Federal Register",
                                     title=item["title"], published=item.get("published", ""))
            elif search.allowed(item["url"]):
                learned += search.learn_page(item["url"], mem, get, source=item["source"], publisher=item.get("publisher", ""),
                                             title=item["title"], published=item.get("published", ""))
        except Exception:  # noqa: BLE001 - one page down doesn't stop the rest
            logger.debug("couldn't learn %s", item.get("url"), exc_info=True)
    mem.embed_missing(200)
    return learned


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
