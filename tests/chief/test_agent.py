# ruff: noqa: E501
"""Chief of Staff agent: graph + vector memory, lookups that send nothing
personal, and answers with citations. Placeholders only; no network."""

from __future__ import annotations

import json
import struct
from datetime import date
from pathlib import Path

import pytest

from shield.chief import outbound, vocab
from shield.chief.memory import Memory, chunks_of

ARTICLE = ("<html><nav>Menu Home Forms</nav><main><h1>H-1B Specialty Occupations</h1><p>" + "An H-1B worker may travel. " * 30 +
           "</p><p>Automatic visa revalidation lets some H-1B workers return from Canada or Mexico after 30 days or less "
           "with an expired visa stamp if their Form I-94 is unexpired.</p></main><footer>Contact</footer></html>")
SITEMAP_INDEX = """<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<sitemap><loc>https://www.uscis.gov/sitemap.xml?page=1</loc></sitemap></sitemapindex>"""
SITEMAP = """<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://www.uscis.gov/working-in-the-united-states/h-1b-specialty-occupations</loc></url>
<url><loc>https://www.uscis.gov/green-card/green-card-eligibility</loc></url>
<url><loc>https://www.uscis.gov/sites/default/files/document/forms/h-1b.pdf</loc></url>
<url><loc>https://www.uscis.gov/es/h-1b</loc></url></urlset>"""


def bag(text: str) -> bytes:
    """A tiny stand-in embedding: counts of a few words."""
    words = ["h-1b", "canada", "revalidation", "green", "card", "fee", "travel", "i-94"]
    low = text.casefold()
    return struct.pack(f"{len(words)}f", *[float(low.count(w)) + 0.01 for w in words])


class Web:
    def __init__(self):
        self.asked = []

    def __call__(self, url):
        self.asked.append(url)
        if url == "https://www.uscis.gov/sitemap.xml":
            return 200, SITEMAP_INDEX.encode()
        if url.startswith("https://www.uscis.gov/sitemap.xml?page="):
            return 200, SITEMAP.encode()
        if "h-1b-specialty-occupations" in url:
            return 200, ARTICLE.encode()
        if "federalregister.gov/api" in url:
            return 200, json.dumps({"results": [{"title": "Visas: Revalidation Notice", "publication_date": "2026-11-02", "html_url": "https://www.federalregister.gov/d/9",
                                                 "raw_text_url": "https://www.federalregister.gov/t/9.txt", "abstract": "A notice about automatic visa revalidation for H-1B workers."}]}).encode()
        if url.endswith("/t/9.txt"):
            return 503, b""
        if "ecfr.gov/api/search" in url:
            return 200, json.dumps({"results": []}).encode()
        raise AssertionError(url)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIELD_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SHIELD_CHIEF_DIR", str(tmp_path / "chief"))
    monkeypatch.setenv("SHIELD_RECORDS_DIR", str(tmp_path / "records"))
    monkeypatch.setenv("SHIELD_KEYFILE", str(tmp_path / "keys" / "master.key"))
    monkeypatch.setenv("SHIELD_CHIEF_EMBED", "0")
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "about-me.toml").write_text('[me]\nname = "Alex Example"\n\n[[person]]\nname = "Jordan Example"\nrelation = "spouse_of me"\naliases = ["my wife"]\n')
    from shield.chief import kb, memory
    from shield.ontology import live
    from shield.ontology import store as ontology
    from shield.records import store as records_store
    from shield.security import master_key

    master_key._cache.clear()
    for mod, attr in ((kb, "_kb"), (memory, "_memory"), (records_store, "_store"), (ontology, "_store")):
        monkeypatch.setattr(mod, attr, None)
    monkeypatch.setattr(live, "_last_stat", None)
    monkeypatch.setattr(live, "_last_check", 0.0)
    yield tmp_path
    master_key._cache.clear()


def test_topics_and_immigration_questions():
    names = [(t.kind, t.name) for t in vocab.topics("Can I go to Canada on an expired H1B visa stamp with my I-94 under 22 CFR 41.112?")]
    assert names == [("country", "Canada"), ("class", "H-1B"), ("concept", "visa stamp"), ("form", "I-94"), ("regulation", "22 CFR 41.112")]
    assert vocab.is_immigration("can an H-4 spouse get an EAD?")
    assert not vocab.is_immigration("remind me to renew my visa")
    assert not vocab.is_immigration("I want to buy ice cream")


def test_query_is_built_from_topics_only(home):
    q = outbound.build("Alex Example (alex@example.com, 732-555-0100, passport X1234567) asks: is H-1B revalidation OK for Canada on 2027-04-01?")
    assert q.text == "H-1B automatic visa revalidation Canada"
    assert outbound.build("what time is it?") is None


def test_check_blocks_anything_personal(home):
    for text in ("H-1B Alex Example", "I-94 Jordan Example", "alex@example.com", "H-1B 12345678"):
        with pytest.raises(outbound.Blocked):
            outbound.check(text)
    outbound.check("H-1B automatic visa revalidation")  # fine


def test_memory_graph_and_search(tmp_path):
    mem = Memory(tmp_path / "m.db", embed=bag, embed_model="bag")
    assert mem.learn("https://www.uscis.gov/a", "Automatic visa revalidation lets H-1B workers come back from Canada. " * 3 + "Keep your I-94.", source="t", publisher="USCIS", title="Revalidation") > 0
    mem.learn("https://www.uscis.gov/b", "A green card holder needs a reentry permit for long trips abroad.", source="t", publisher="USCIS", title="Green card travel")
    assert mem.learn("https://www.uscis.gov/a", "Automatic visa revalidation lets H-1B workers come back from Canada. " * 3 + "Keep your I-94.", source="t") == 0  # unchanged
    near = {n for _, n, _ in mem.neighbours([vocab.Topic("concept", "automatic visa revalidation")])}
    assert {"H-1B", "Canada", "I-94"} <= near
    hits = mem.search("does revalidation work for H-1B after Canada?")
    assert hits[0].url == "https://www.uscis.gov/a" and set(hits[0].why) == {"keywords", "meaning", "graph"}
    assert mem.covers("revalidation for H-1B?", hits) and not mem.covers("what is the H-1B lottery?", [])
    assert mem.stats()["with_vectors"] == mem.stats()["passages"]
    assert len(chunks_of("Sentence one. " * 200)) > 2


def test_lookup_matches_uscis_pages_on_the_mac_and_logs_what_was_sent(home):
    from shield.chief import search
    from shield.chief.kb import get_kb
    from shield.chief.memory import get_memory

    web = Web()
    found = search.lookup("Can Alex Example, as an H-1B worker, use automatic visa revalidation?", get=web)
    assert found.query == "H-1B automatic visa revalidation"
    assert "https://www.uscis.gov/working-in-the-united-states/h-1b-specialty-occupations" in found.pages
    assert "https://www.federalregister.gov/d/9" in found.pages  # learned from its abstract when the text failed
    assert not any("Alex" in u or "Example" in u for u in web.asked)
    sent = [o["sent"] for o in get_kb().outbound(50)]
    assert "H-1B automatic visa revalidation" in sent and all("Alex" not in s for s in sent)
    assert all(search.allowed(u) for u in web.asked)
    passage = get_memory().search("automatic visa revalidation Canada")[0].text
    assert "Menu Home" not in passage  # main content only


def test_lookup_refuses_other_hosts():
    from shield.chief import search

    assert not search.allowed("https://www.reddit.com/r/immigration")
    assert not search.allowed("http://www.uscis.gov/")


class Model:
    def __init__(self, reply="Yes, if the trip is 30 days or less [1]. Not legal advice: confirm with your immigration attorney."):
        self.reply, self.prompts = reply, []

    def generate(self, messages, **kw):
        self.prompts.append(messages[1].content)
        return {"content": "<think>hmm</think>" + self.reply}


def _records():
    from shield.records.store import get_records

    store = get_records()
    store.add("passport", whose="me", expires="2031-03-01", number="X1234567")
    store.add("us_visa", whose="Jordan Example", label="H-4 visa stamp", expires="2026-10-01")
    return store


def test_answer_cites_sources_and_masks_the_prompt(home):
    from shield.chief.agent import ChiefOfStaff

    _records()
    model = Model()
    found = ChiefOfStaff(model, "local", fetcher=Web(), today=date(2026, 12, 26)).answer(
        "Can Jordan Example, on H-1B, use automatic visa revalidation?")
    assert found.used_model and found.looked_up == "H-1B automatic visa revalidation"
    assert "<think>" not in found.text and "Sources:\n[1]" in found.text
    prompt = model.prompts[0]
    assert "Jordan" not in prompt and "X1234567" not in prompt
    assert "Family member 1: US visa stamp (H-4) expired 2026-10-01" in prompt and "You: Passport valid to 2031-03-01" in prompt
    assert "<source>" in prompt


def test_answer_without_a_model_quotes_sources(home):
    from shield.chief.agent import ChiefOfStaff

    found = ChiefOfStaff(None, "", fetcher=Web()).answer("Does automatic visa revalidation cover H-1B workers?")
    assert found.text.startswith("Checked rule: Automatic visa revalidation (22 CFR 41.112)")
    assert "\n\nWhat the official sources say:" in found.text and "[1]" in found.text and not found.used_model


def test_offline_and_nothing_known(home):
    from shield.chief.agent import ChiefOfStaff

    found = ChiefOfStaff(None, "", online=False).answer("What is the H-1B lottery?")
    assert "looking it up online is off" in found.text and found.looked_up == ""


def test_sam_hands_immigration_questions_to_the_chief(home, monkeypatch):
    from shield.agents.personal import PersonalAssistantAgent
    from shield.chief import agent as chief_agent

    seen = []
    monkeypatch.setattr(chief_agent.ChiefOfStaff, "answer", lambda self, q: seen.append(q) or chief_agent.Answer("From official sources [1].", [{"n": "1"}], "H-1B"))
    sam = PersonalAssistantAgent.__new__(PersonalAssistantAgent)
    sam._engine, sam._model, sam._timezone, sam._bus = None, "local", "", None
    result = sam._chief_of_staff("can an H-4 spouse get an EAD?")
    assert result.content == "From official sources [1]." and result.metadata["chief"] and seen
    assert sam._chief_of_staff("remind me about my visa") is None


def test_refresh_learns_rule_sources_and_skips_court_stories(home):
    from tests.chief.test_chief import fake

    from shield.chief.memory import get_memory
    from shield.chief.refresh import learn_into_memory, refresh

    refresh(get=fake(), on_file=[], learn=False)
    from shield.chief.kb import get_kb

    articles = [{"source": "uscis-news", "title": "Man Sentenced for H-1B Visa Fraud", "url": "https://www.uscis.gov/x", "summary": ""},
                {"source": "uscis-news", "title": "Bakery opens", "url": "https://www.uscis.gov/y", "summary": ""}]
    learn_into_memory(get_kb(), fake(), articles)
    urls = {p["url"] for p in get_memory().pages()}
    assert "https://www.ecfr.gov/current/title-22/chapter-I/subchapter-E/part-41/subpart-L/section-41.112" in urls or any("41.112" in u for u in urls)
    assert "https://www.uscis.gov/x" not in urls and "https://www.uscis.gov/y" not in urls
    hit = get_memory().search("automatic visa revalidation 30 days contiguous territory")[0]
    assert "not exceeding 30 days" in hit.text


H4 = (Path(__file__).parent / "fixtures" / "ecfr_8_h4_ead.txt").read_text()


def test_h4_ead_rule_is_verified_and_leads_the_answer(home):
    from shield.chief import rules
    from shield.chief.agent import ChiefOfStaff

    rule = rules.get("us.h4_ead")
    assert rules.check(rule, {"ecfr-8-274a.12": H4, "ecfr-8-214.2": H4})["status"] == "verified"
    assert [r.id for r in rules.matching("can an H-4 spouse get an EAD?")] == ["us.h4_ead"]
    assert rules.matching("what is the H-1B fee?") == []
    model = Model("Yes, with an approved I-140 [1].")
    found = ChiefOfStaff(model, "local", online=False).answer("can an H-4 spouse get an EAD?")
    assert found.text.startswith("Checked rule: H-4 spouse work permit (EAD, category (c)(26))")
    assert "approved I-140" in found.text and "never contradict" in model.prompts[0]


def test_long_regulations_are_learned_around_the_cited_wording():
    from shield.chief.memory import MAX_TEXT
    from shield.chief.refresh import excerpt

    page = "Filler text about other things. " * 30000 + H4 + " More filler. " * 30000
    part = excerpt("ecfr-8-214.2", page)
    assert len(page) > MAX_TEXT >= len(part)
    assert "H-4 nonimmigrant status does not confer eligibility for employment authorization" in part
