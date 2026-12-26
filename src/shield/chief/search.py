# ruff: noqa: E501
"""Looking things up online, official sites only, with nothing personal sent.

- USCIS pages: the public USCIS site map is downloaded (weekly) and matched
  against the question's topics **on the Mac**; only the chosen page
  addresses are requested. Your question is never sent.
- Federal Register and eCFR search: only the query built by
  ``outbound.build`` (vocabulary topics like "H-1B automatic visa
  revalidation") is sent.
- Every request goes through the network gate ("official sources") to an
  allowed host, and is logged (``shield chief outbound``).
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Dict, List, Optional
from xml.etree import ElementTree as ET

from shield.chief import outbound, vocab
from shield.chief.kb import KB, get_kb
from shield.chief.memory import Memory, get_memory
from shield.chief.refresh import Fetcher, fetch, html_text

HOSTS = ("www.ecfr.gov", "www.uscis.gov", "www.federalregister.gov", "www.canada.ca", "www.cbp.gov", "travel.state.gov")
SITEMAP = "https://www.uscis.gov/sitemap.xml"
SITEMAP_DAYS = 7
_FR_AGENCIES = ("homeland-security-department", "u-s-citizenship-and-immigration-services",
                "u-s-customs-and-border-protection", "state-department")


def allowed(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == "https" and parts.hostname in HOSTS


def _get(get: Fetcher, url: str, destination: str, sent: str = "") -> bytes:
    if not allowed(url):
        raise ValueError(f"not an official source: {urllib.parse.urlsplit(url).hostname}")
    outbound.log(destination, sent or url)
    status, body = get(url)
    if status != 200 or not body:
        raise RuntimeError(f"HTTP {status}")
    return body


def main_text(raw: str) -> str:
    """The page's main content (not menus and footers), as text."""
    for tag in ("main", "article"):
        m = re.search(rf"(?is)<{tag}\b[^>]*>(.*)</{tag}>", raw)
        if m and len(m.group(1)) > 500:
            return html_text(m.group(1))
    return html_text(raw)


def _title(raw: str) -> str:
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", raw)
    return html_text(m.group(1)).split(" | ")[0].strip() if m else ""


# -- USCIS site map: matched on the Mac -------------------------------------------------------

def refresh_sitemap(kb: KB, get: Fetcher, force: bool = False) -> int:
    """Download the USCIS site map (page addresses only). Returns the number kept."""
    last = kb.meta("sitemap_at")
    if last and not force and time.time() - float(last) < SITEMAP_DAYS * 86400:
        return 0
    index = ET.fromstring(_get(get, SITEMAP, "uscis site map"))
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    pages = [e.text.strip() for e in index.iter(f"{ns}loc") if e.text] if index.tag.endswith("sitemapindex") else [SITEMAP]
    urls: List[str] = []
    for page in pages[:12]:
        body = _get(get, page, "uscis site map") if page != SITEMAP or not urls else b""
        root = ET.fromstring(body) if body else index
        urls += [e.text.strip() for e in root.iter(f"{ns}loc") if e.text]
    keep = sorted({u for u in urls if allowed(u) and "/sites/default/files/" not in u and "/es/" not in u
                   and not re.search(r"\.(pdf|csv|xlsx?|docx?|zip)$", u, re.I) and "?" not in u})
    kb.set_sitemap(keep)
    kb.set_meta("sitemap_at", str(time.time()))
    return len(keep)


def _slug_terms(topic: vocab.Topic) -> List[str]:
    name = topic.name.casefold()
    if topic.kind in ("form", "class"):
        return [name]
    return [w for w in re.split(r"[\s/]+", name) if len(w) > 2]


def match_sitemap(kb: KB, question: str, limit: int = 2) -> List[str]:
    """USCIS page addresses whose path matches the question's topics (done here, on the Mac)."""
    asked = [t for t in vocab.topics(question) if t.kind in ("form", "class", "concept")]
    if not asked:
        return []
    scored = []
    for url in kb.sitemap():
        path = urllib.parse.urlsplit(url).path.casefold()
        words = set(re.split(r"[/_]+|-(?![0-9])", path))
        score = 0.0
        for t in asked:
            terms = _slug_terms(t)
            if t.kind in ("form", "class"):
                score += 2.0 if re.search(rf"(?<![a-z0-9]){re.escape(terms[0])}(?![0-9])", path) else 0.0
            elif terms and all(w in words for w in terms):
                score += 1.5
        if score >= 2.0:
            scored.append((score, -len(path), url))
    scored.sort(reverse=True)
    return [u for _, _, u in scored[:limit]]


# -- official searches: only the built query is sent -------------------------------------------

def federal_register(query: outbound.Query, get: Fetcher, limit: int = 2) -> List[Dict[str, str]]:
    params = [("conditions[term]", query.text), ("order", "relevance"), ("per_page", str(limit))]
    params += [("conditions[agencies][]", a) for a in _FR_AGENCIES]
    params += [("fields[]", f) for f in ("title", "publication_date", "html_url", "raw_text_url", "type", "abstract")]
    url = "https://www.federalregister.gov/api/v1/documents.json?" + urllib.parse.urlencode(params)
    data = json.loads(_get(get, url, "federal register search", query.text))
    return [{"title": d.get("title", ""), "url": d.get("html_url", ""), "text_url": d.get("raw_text_url", ""),
             "published": d.get("publication_date", ""), "publisher": "Federal Register", "abstract": d.get("abstract") or ""}
            for d in data.get("results", [])]


def ecfr(query: outbound.Query, get: Fetcher, limit: int = 2) -> List[Dict[str, str]]:
    # Regulations use concept words, not visa classes or form numbers: search with those.
    words = " ".join(t.name for t in query.topics if t.kind in ("concept", "regulation")) or query.text
    outbound.check(words)
    url = "https://www.ecfr.gov/api/search/v1/results?" + urllib.parse.urlencode({"query": words, "per_page": "20"})
    data = json.loads(_get(get, url, "ecfr search", words))
    out, seen = [], set()
    for r in data.get("results", []):
        h = r.get("hierarchy", {})
        if str(h.get("title")) not in ("8", "22") or not h.get("section") or h["section"] in seen:
            continue
        seen.add(h["section"])
        out.append({"title_number": str(h["title"]), "section": h["section"],
                    "title": f"{h['title']} CFR {h['section']} {r.get('headings', {}).get('section', '')}".strip(),
                    "url": f"https://www.ecfr.gov/current/title-{h['title']}/section-{h['section']}", "publisher": "eCFR"})
        if len(out) >= limit:
            break
    return out


def _ecfr_section(item: Dict[str, str], get: Fetcher) -> str:
    titles = json.loads(_get(get, "https://www.ecfr.gov/api/versioner/v1/titles.json", "ecfr"))["titles"]
    as_of = next(t["up_to_date_as_of"] for t in titles if str(t["number"]) == item["title_number"])
    raw = _get(get, f"https://www.ecfr.gov/api/versioner/v1/full/{as_of}/title-{item['title_number']}.xml?section={item['section']}", "ecfr")
    return f"[eCFR up to date as of {as_of}] " + html_text(raw.decode("utf-8", "replace"))


# -- learning pages -------------------------------------------------------------------------------

def learn_page(url: str, mem: Memory, get: Fetcher, *, source: str = "page", publisher: str = "", title: str = "", published: str = "") -> int:
    raw = _get(get, url, "official page").decode("utf-8", "replace")
    text = main_text(raw) if "<" in raw[:2000] else raw
    host = urllib.parse.urlsplit(url).hostname or ""
    publisher = publisher or {"www.uscis.gov": "USCIS", "www.cbp.gov": "CBP", "travel.state.gov": "Department of State",
                              "www.canada.ca": "IRCC", "www.federalregister.gov": "Federal Register", "www.ecfr.gov": "eCFR"}.get(host, host)
    return mem.learn(url, text, source=source, publisher=publisher, title=title or _title(raw), published=published)


@dataclass
class Lookup:
    query: str = ""
    pages: List[str] = field(default_factory=list)
    learned: int = 0
    failed: Dict[str, str] = field(default_factory=dict)
    blocked: str = ""


def lookup(question: str, mem: Optional[Memory] = None, kb: Optional[KB] = None, get: Optional[Fetcher] = None) -> Lookup:
    """Look the question's topics up on official sites and learn what's found."""
    mem, kb, get = mem or get_memory(), kb or get_kb(), get or fetch
    result = Lookup()
    try:
        query = outbound.build(question)
    except outbound.Blocked as exc:
        result.blocked = str(exc)
        return result
    try:
        refresh_sitemap(kb, get)
    except Exception as exc:  # noqa: BLE001
        result.failed["uscis site map"] = f"{type(exc).__name__}: {exc}"[:200]
    for url in match_sitemap(kb, question):
        if mem.has(url):
            continue
        try:
            result.learned += learn_page(url, mem, get, source="uscis")
            result.pages.append(url)
        except Exception as exc:  # noqa: BLE001
            result.failed[url] = f"{type(exc).__name__}: {exc}"[:200]
    if query is None:
        return result
    result.query = query.text
    try:
        for item in federal_register(query, get):
            if mem.has(item["url"]):
                continue
            try:  # the full text; the site sometimes answers automated reads with a check page
                text = html_text(_get(get, item["text_url"], "official page").decode("utf-8", "replace")) if allowed(item["text_url"]) else ""
            except Exception:  # noqa: BLE001
                text = ""
            text = text if len(text) > 500 else f"{item['title']}. {item['abstract']}"
            result.learned += mem.learn(item["url"], text, source="federal-register", publisher=item["publisher"],
                                        title=item["title"], published=item["published"])
            result.pages.append(item["url"])
    except Exception as exc:  # noqa: BLE001
        result.failed["federal register"] = f"{type(exc).__name__}: {exc}"[:200]
    try:
        for item in ecfr(query, get):
            if not mem.has(item["url"]):
                result.learned += mem.learn(item["url"], _ecfr_section(item, get), source="ecfr", publisher="eCFR", title=item["title"])
                result.pages.append(item["url"])
    except Exception as exc:  # noqa: BLE001
        result.failed["ecfr"] = f"{type(exc).__name__}: {exc}"[:200]
    return result
