# ruff: noqa: E501
"""Chief of Staff: rules checked against official text, news, and automatic
visa revalidation applied to records. Placeholders only; no network."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from shield.chief import rules as chief_rules
from shield.chief.refresh import refresh

REG = (Path(__file__).parent / "fixtures" / "ecfr_22_41_112_d.txt").read_text()
CANADA = "<html><body><h1>Entry requirements</h1><p>You may need a visitor visa or an electronic travel authorization (eTA).</p><h3>American citizens</h3><p>It’s recommended that you always travel with a valid passport as it’s the only reliable and universally accepted travel and ID document.</p></body></html>"
RSS = """<?xml version="1.0"?><rss><channel><title>All News</title>
<item><title>DHS Ends Automatic Extension of Employment Authorization</title><link>https://www.uscis.gov/a</link><pubDate>Wed, 29 Oct 25 09:08:42 -0400</pubDate><description>EAD news</description></item>
<item><title>Man Sentenced in H-1B Fraud Conspiracy</title><link>https://www.uscis.gov/b</link><pubDate>Thu, 23 Apr 26 11:58:16 -0400</pubDate><description></description></item>
<item><title>USCIS Updates Naturalization Application</title><link>https://www.uscis.gov/c</link><pubDate>Thu, 17 Dec 26 14:07:43 -0500</pubDate><description></description></item>
</channel></rss>"""
FR = {"results": [{"title": "Visas: Automatic Revalidation Changes", "publication_date": "2026-11-02", "html_url": "https://www.federalregister.gov/d/1",
                   "document_number": "2026-1", "type": "Rule", "abstract": "Amends nonimmigrant visa rules."},
                  {"title": "Fisheries of the Northeastern United States", "publication_date": "2026-11-03", "html_url": "https://www.federalregister.gov/d/2",
                   "document_number": "2026-2", "type": "Rule", "abstract": ""}]}


def fake(reg=REG, canada=CANADA):
    def get(url):
        if url.endswith("titles.json"):
            return 200, json.dumps({"titles": [{"number": 22, "up_to_date_as_of": "2026-12-22"}]}).encode()
        if "ecfr.gov/api/versioner/v1/full" in url:
            return 200, f"<section><p>{reg}</p></section>".encode()
        if "canada.ca" in url:
            return (200, canada.encode()) if canada else (503, b"")
        if "uscis.gov" in url:
            return 200, RSS.encode()
        if "federalregister.gov" in url:
            return 200, json.dumps(FR).encode()
        raise AssertionError(url)
    return get


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIELD_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SHIELD_CHIEF_DIR", str(tmp_path / "chief"))
    monkeypatch.setenv("SHIELD_RECORDS_DIR", str(tmp_path / "records"))
    monkeypatch.setenv("SHIELD_KEYFILE", str(tmp_path / "keys" / "master.key"))
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "about-me.toml").write_text('[me]\nname = "Alex Example"\n\n[[person]]\nname = "Jordan Example"\nrelation = "spouse_of me"\naliases = ["my wife"]\n')
    from shield.chief import kb
    from shield.ontology import live
    from shield.ontology import store as ontology
    from shield.records import store as records_store
    from shield.security import master_key

    master_key._cache.clear()
    for mod, attr in ((kb, "_kb"), (records_store, "_store"), (ontology, "_store")):
        monkeypatch.setattr(mod, attr, None)
    monkeypatch.setattr(live, "_last_stat", None)
    monkeypatch.setattr(live, "_last_check", 0.0)
    yield tmp_path
    master_key._cache.clear()


def test_rules_are_verified_against_the_official_text(home):
    assert chief_rules.status("us.avr")["status"] == "unverified"
    assert "Not yet checked" in chief_rules.status_line("us.avr")
    report = refresh(get=fake(), on_file=[])
    assert report.rules["us.avr"] == {"status": "verified", "missing": [], "unread": []}
    assert report.rules["canada.visitor"]["status"] == "verified"
    assert chief_rules.status_line("us.avr").startswith("Checked against the official text (U.S. Department of State (eCFR))")


def test_a_changed_page_flags_the_rule(home):
    refresh(get=fake(), on_file=[])
    changed = REG.replace("not exceeding 30 days", "not exceeding 15 days")
    report = refresh(get=fake(reg=changed), on_file=[])
    assert report.rules["us.avr"]["status"] == "changed" and "ecfr-22-41.112" in report.changed
    assert report.rules["us.avr"]["missing"] == ["after an absence not exceeding 30 days solely in contiguous territory"]
    assert chief_rules.status_line("us.avr").startswith("Warning: the official page changed")


def test_unreachable_source_keeps_the_last_good_copy(home):
    refresh(get=fake(), on_file=[])
    report = refresh(get=fake(canada=None), on_file=[])
    assert "ircc-entry-requirements" in report.failed
    assert report.rules["canada.visitor"]["status"] == "verified"  # checked against the last good copy


def test_news_matches_documents_and_skips_court_stories(home):
    report = refresh(get=fake(), on_file=[("ead", ""), ("us_visa", "H-1B visa stamp")])
    titles = {n["title"]: n["matched"] for n in report.news_new}
    assert titles == {"DHS Ends Automatic Extension of Employment Authorization": ["ead", "employment authorization"],
                      "Visas: Automatic Revalidation Changes": ["automatic revalidation", "nonimmigrant visa"]}
    assert refresh(get=fake(), on_file=[("ead", "")]).news_new == []  # only new items
    from shield.chief import kb
    from shield.chief.refresh import notify_news

    assert notify_news() == 2 and notify_news() == 0
    assert kb.get_kb().news()[0]["published"] == "2026-11-02"  # RSS dates normalised to sort


def _family(store):
    for who in ("me", "Jordan Example"):
        store.add("passport", whose=who, expires="2031-03-01")
        store.add("us_visa", whose=who, expires="2026-10-01")
        store.add("i94", whose=who, expires="2027-09-30")
        store.add("canada_visa", whose=who, expires="2030-05-01")


def test_avr_in_trip_checks(home):
    from shield.records.rules import trip_check
    from shield.records.store import get_records

    store = get_records()
    _family(store)
    today = date(2026, 12, 26)
    short = trip_check(store, date(2027, 4, 1), date(2027, 4, 10), "Canada", ["me"], today)
    assert [i.level for i in short] == ["note"] and "automatic visa revalidation lets you come back on it" in short[0].text
    long = trip_check(store, date(2027, 6, 1), date(2027, 7, 15), "Canada", ["me"], today)
    assert long[0].level == "warning" and "the trip is 44 days" in long[0].text
    late = trip_check(store, date(2027, 9, 25), date(2027, 10, 5), "Mexico", ["me"], today)
    assert any("the I-94 ends Sep 30, 2027" in i.text for i in late)
    india = trip_check(store, date(2027, 4, 1), date(2027, 4, 10), "India", ["me"], today)
    assert india[0].level == "warning" and "revalidation" not in india[0].text


def test_avr_needs_an_i94_on_file(home):
    from shield.records.rules import trip_check
    from shield.records.store import get_records

    store = get_records()
    store.add("passport", whose="me", expires="2031-03-01")
    store.add("us_visa", whose="me", expires="2026-10-01")
    found = trip_check(store, date(2027, 4, 1), date(2027, 4, 10), "Canada", ["me"], date(2026, 12, 26))
    assert found[0].level == "warning" and "add your I-94" in found[0].text


def test_sam_canada_window_and_news(home):
    from shield.agents import fast_path
    from shield.records import answers
    from shield.records.store import get_records

    store = get_records()
    _family(store)
    refresh(get=fake(), on_file=[("us_visa", ""), ("ead", "")])
    today = date(2026, 12, 26)
    text = answers.answer("when can we travel to Canada?", today, store).text
    assert "You can visit Canada (trips of 30 days or less) until about Sep 30, 2027, limited by the I-94" in text
    assert "US visa stamp has expired, but automatic visa revalidation lets you come back on it" in text
    assert "Together: until about Sep 30, 2027." in text and "Checked against the official text" in text
    abroad = answers.answer("until when can we travel abroad?", today, store).text
    assert "Together: not until" in abroad and 'ask "when can we travel to Canada?"' in abroad
    spring = answers.answer("can we travel to Mexico over spring break?", today, store).text
    assert "checked as a trip of up to 30 days" in spring and "Note for everyone" in spring
    news = fast_path.answer("any immigration news?", today=today)
    assert news.intent == "chief" and "Visas: Automatic Revalidation Changes" in news.text


def test_gate_allows_only_the_official_hosts():
    from shield.security import egress

    assert egress.decide("www.ecfr.gov").allowed and egress.decide("www.canada.ca").allowed
    assert not egress.decide("www.reddit.com").allowed


def test_daily_does_nothing_without_records(home, monkeypatch):
    import threading

    from shield.chief.refresh import daily

    started = []
    monkeypatch.setattr(threading.Thread, "start", lambda self: started.append(self.name))
    daily()
    assert started == []
