# ruff: noqa: E501
"""The temporal graph: dated facts with validity windows, invalidation
instead of deletion, episodes; the Visa Bulletin history built on it, its
alerts and answers. Trimmed official USCIS pages; placeholders; no network."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from shield.chief import bulletin, facts, vocab

FX = Path(__file__).parent / "fixtures"
CHARTS = (FX / "uscis_filing_charts.html").read_text()
JANUARY = (FX / "uscis_chart_january_2027.html").read_text()
JULY = (FX / "uscis_chart_july_2026.html").read_text()


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIELD_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("SHIELD_CHIEF_DIR", str(tmp_path / "chief"))
    monkeypatch.setenv("SHIELD_RECORDS_DIR", str(tmp_path / "records"))
    monkeypatch.setenv("SHIELD_KEYFILE", str(tmp_path / "keys" / "master.key"))
    monkeypatch.setenv("SHIELD_CHIEF_EMBED", "0")
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "about-me.toml").write_text('[me]\nname = "Alex Example"\n')
    from shield.chief import kb, memory
    from shield.records import store as records_store
    from shield.security import master_key

    master_key._cache.clear()
    monkeypatch.setattr(kb, "_kb", None)
    monkeypatch.setattr(memory, "_memory", None)
    monkeypatch.setattr(records_store, "_store", None)
    yield tmp_path
    master_key._cache.clear()


def test_facts_keep_history_instead_of_overwriting(home):
    from shield.chief.memory import get_memory

    layer = facts.of(get_memory())
    ep = layer.episode("test", "https://www.uscis.gov/x", "v1")
    topic = vocab.Topic("concept", "visa bulletin")
    assert layer.assert_fact("EB-2 India", "filing cutoff", "2015-01-15", valid_from="2027-01-01", valid_to="2027-01-31", episode=ep, topic=topic)[1] == "new"
    assert layer.assert_fact("EB-2 India", "filing cutoff", "2015-01-15", valid_from="2027-01-01", valid_to="2027-01-31", episode=ep, topic=topic)[1] == "same"
    ep2 = layer.episode("test", "https://www.uscis.gov/x", "v2 (corrected)")
    assert layer.assert_fact("EB-2 India", "filing cutoff", "2015-03-01", valid_from="2027-01-01", valid_to="2027-01-31", episode=ep2, topic=topic)[1] == "changed"
    every = layer.history("EB-2 India", "filing cutoff", include_invalid=True)
    assert [f.object for f in every] == ["2015-01-15", "2015-03-01"] and not every[0].current and every[1].current
    assert layer.at("EB-2 India", "filing cutoff", "2027-01-15").object == "2015-03-01"
    assert layer.at("EB-2 India", "filing cutoff", "2027-02-15") is None
    old, new = layer.changes()[0]
    assert (old.object, new.object) == ("2015-01-15", "2015-03-01")
    assert [f.subject for f in layer.about([topic], "2027-01-20")] == ["EB-2 India"]
    assert layer.stats() == {"facts": 1, "superseded": 1, "episodes": 2}


def test_reads_month_chart_and_history_links():
    jan, jul = bulletin.chart_page(JANUARY), bulletin.chart_page(JULY)
    assert (jan["month"], jan["chart"]) == ("January 2027", "Dates for Filing")
    assert (jul["month"], jul["chart"]) == ("July 2026", "Final Action Dates")
    assert jul["employment"]["2nd"]["INDIA"] == "U" and jan["employment"]["2nd"]["INDIA"] == "2015-01-15"
    links = bulletin.history_links(CHARTS)
    assert links[0]["month"] == "January 2026" and all(u["url"].startswith("https://www.uscis.gov/green-card/") for u in links)
    assert bulletin.category_of("Other Workers") == "EB-3 Other Workers" and bulletin.category_of("2nd") == "EB-2"
    assert bulletin.subject("EB-2", "India") == "EB-2 India" and bulletin.subject("EB-3", "Canada") == "EB-3 all other countries"


def test_bulletin_history_timeline_alerts_and_answers(home, monkeypatch):
    from shield.chief import i485
    from shield.chief.kb import get_kb
    from shield.chief.memory import get_memory
    from shield.records.store import get_records

    get_records().add("i140", whose="me", category="EB-2", priority_date="2016-03-01", country="India")
    pages = {bulletin.CHARTS_PAGE: CHARTS}
    for m in bulletin.designations(CHARTS):
        pages[m["url"]] = JANUARY if m["month"] == "January 2027" else JANUARY.replace("January 2027", m["month"])
    for h in bulletin.history_links(CHARTS):
        pages[h["url"]] = JULY.replace("July 2026", h["month"])
    asked = []

    def get(url):
        asked.append(url)
        return (200, pages[url].encode()) if url in pages else (404, b"")

    pushes = []
    monkeypatch.setattr("shield.push.devices.devices", lambda: [1])
    monkeypatch.setattr("shield.push.notify.send_all", lambda payload, **kw: pushes.append(payload))
    from shield.chief.refresh import check_bulletin

    kb, mem = get_kb(), get_memory()
    monkeypatch.setattr("shield.chief.refresh.HISTORY_MONTHS", 10)  # fixture history: Jan-Aug 2026; today is Dec 2026
    import shield.chief.bulletin as bmod
    real_read = bmod.read
    monkeypatch.setattr(bmod, "read", lambda get, **kw: real_read(get, today=date(2026, 12, 27), **kw))
    _, changes = check_bulletin(kb, get)
    uscis = [u for u in asked if u.startswith("https://www.uscis.gov/")]
    assert len(uscis) == 1 + 2 + 7  # January 2026 is outside the window
    assert sorted(set(asked) - set(uscis)) == [bulletin.dos_url("December 2026"), bulletin.dos_url("January 2027")]  # Final Action Dates
    asked.clear()
    check_bulletin(kb, get)
    assert len(asked) == 1 + 2  # history is read once; a State Department page that refused is retried once a day
    assert any(c["subject"] == "EB-2 India" and c["month"] == "January 2027" for c in changes)
    steps = bulletin.timeline(mem, "EB-2 India", 12)
    assert [s.month for s in steps][-3:] == ["August 2026", "December 2026", "January 2027"]  # fixture history: Jan-Aug 2026
    switch = next(s for s in steps if s.month == "December 2026")
    assert switch.chart == "Dates for Filing" and switch.moved == "USCIS switched to the Dates for Filing chart"
    assert pushes == []  # the first run reads history silently

    # A later run: USCIS posts February 2027 with EB-2 India moved forward.
    feb = JANUARY.replace("January 2027", "February 2027").replace("15JAN15", "01JUN15")
    pages[bulletin.CHARTS_PAGE] = CHARTS.replace("December 2026", "February 2027")
    for m in bulletin.designations(pages[bulletin.CHARTS_PAGE]):
        if m["month"] == "February 2027":
            pages[m["url"]] = feb
    asked.clear()
    _, changes = check_bulletin(kb, get)
    assert not [u for u in asked if "-12" in u.rsplit("based", 1)[-1]]  # months already known aren't read again
    assert [p["body"] for p in pushes] == ["February 2027: your category's cutoff moved forward 4.5 months. Details: shield chief i485"]
    assert "EB-2" not in pushes[0]["body"] and "India" not in pushes[0]["body"]  # nothing specific on the lock screen
    check_bulletin(kb, get)
    assert len(pushes) == 1  # once per month

    text = "\n".join(i485.timeline_lines("how has my priority date moved?"))
    assert "February 2027" in text and "moved forward 4.5 months" in text and "Your priority date is" in text
    assert "EB-3 Philippines" in "\n".join(i485.timeline_lines("what was the cutoff for EB-3 Philippines last month?"))
    from shield.agents import fast_path
    from shield.router import classify

    assert classify("how has EB-2 India moved over the last year?").intent == "chief.i485"
    assert "filing cutoff by month" in fast_path.answer("how has EB-2 India moved over the last year?", today=date(2027, 1, 20)).text


def test_rule_state_is_a_dated_fact(home):
    from shield.chief import rules
    from shield.chief.memory import get_memory
    from shield.chief.refresh import _rule_fact

    rule = rules.get("us.h1b_grace")
    _rule_fact(rule, "verified")
    _rule_fact(rule, "verified")
    _rule_fact(rule, "changed")
    every = facts.of(get_memory()).history(rule.title, "official text", include_invalid=True)
    assert [f.object for f in every] == ["matches the checked rule", "changed: re-check needed"] and not every[0].current


def test_green_card_page_api(home, monkeypatch):
    """The app's green card page: data from records and the bulletin history,
    checklist ticks, and never a receipt number."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from shield.chief.kb import get_kb
    from shield.chief.refresh import check_bulletin
    from shield.records.store import get_records
    from shield.server.records_routes import router

    store = get_records()
    store.add("i140", whose="me", category="EB-2", priority_date="2016-03-01", country="India", number="IOE0000000123")
    store.add("passport", whose="me", expires="2031-03-01")
    store.add("passport", whose="Jordan Example", expires="2030-03-01")
    store.add("passport", whose="Maya", country="USA", expires="2030-03-01")
    pages = {bulletin.CHARTS_PAGE: CHARTS}
    for m in bulletin.designations(CHARTS):
        pages[m["url"]] = JANUARY if m["month"] == "January 2027" else JANUARY.replace("January 2027", m["month"])
    for h in bulletin.history_links(CHARTS):
        pages[h["url"]] = JULY.replace("July 2026", h["month"])
    monkeypatch.setattr("shield.chief.refresh.HISTORY_MONTHS", 10)
    import shield.chief.bulletin as bmod
    real_read = bmod.read
    monkeypatch.setattr(bmod, "read", lambda get, **kw: real_read(get, today=date(2026, 12, 27), **kw))
    check_bulletin(get_kb(), lambda url: (200, pages[url].encode()) if url in pages else (404, b""))

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    res = client.get("/api/records/green-card")
    assert res.status_code == 200 and "IOE0000000123" not in res.text
    body = res.json()
    (pet,) = body["petitions"]
    assert (pet["whose"], pet["category"], pet["priority_date"], pet["subject"]) == ("me", "EB-2", "2016-03-01", "EB-2 India")
    assert "number" not in pet and [s["month"] for s in pet["standing"]] == ["December 2026", "January 2027"]
    assert pet["timeline"][-1]["month"] == "January 2027" and pet["projection"]["chart"] == "Dates for Filing"
    assert [p["whose"] for p in body["people"]] == ["me", "Jordan Example"] and body["not_filing"] == ["Maya"]
    me = body["people"][0]
    assert me["role"] == "principal" and me["total"] == len(me["items"]) and "Not legal advice" in body["note"]
    assert next(i for i in me["items"] if i["id"] == "photo_id")["status"] == "on file"

    res = client.post("/api/records/green-card/checklist", json={"whose": "me", "item": "medical", "status": "ready"})
    assert res.status_code == 200
    assert next(i for i in res.json()["people"][0]["items"] if i["id"] == "medical")["status"] == "ready"
    assert store.checklist()[("me", "medical")] == "ready"
    for bad in ({"whose": "me", "item": "nope", "status": "ready"}, {"whose": "Nobody", "item": "medical", "status": "ready"},
                {"whose": "me", "item": "medical", "status": "done"}):
        assert client.post("/api/records/green-card/checklist", json=bad).status_code == 422
    res = client.post("/api/records/green-card/checklist", json={"whose": "Jordan Example", "item": "_applicant", "status": "not needed"})
    assert [p["whose"] for p in res.json()["people"]] == ["me"]

    from shield.lists.access import is_list_path

    assert not is_list_path("/api/records/green-card") and not is_list_path("/api/records/green-card/checklist")


DOS_JANUARY = (FX / "dos_bulletin_january_2027.html").read_text()


def test_final_action_dates_from_the_state_department(home, monkeypatch):
    """Final Action Dates (when approval can happen): from travel.state.gov for
    months USCIS designates Dates for Filing, from USCIS's own page when it
    designates Final Action Dates; a page that can't be read is never guessed."""
    from shield.chief import i485
    from shield.chief.kb import get_kb
    from shield.chief.memory import get_memory
    from shield.chief.refresh import check_bulletin
    from shield.records.store import get_records

    table = bulletin.final_action_table(DOS_JANUARY, "January 2027")
    assert table["2nd"]["INDIA"] == "2013-01-01" and table["1st"]["ALL"] == "C"  # section A, not B or the family table
    assert bulletin.final_action_table(DOS_JANUARY, "February 2027") == {}  # another month's page
    assert bulletin.final_action_table("<title>Attention Required! | Cloudflare</title>", "January 2027") == {}
    assert bulletin.dos_url("October 2026").endswith("/visa-bulletin/2027/visa-bulletin-for-october-2026.html")

    get_records().add("i140", whose="me", category="EB-2", priority_date="2012-06-01", country="India")
    pages = {bulletin.CHARTS_PAGE: CHARTS, bulletin.dos_url("January 2027"): DOS_JANUARY}
    for m in bulletin.designations(CHARTS):
        pages[m["url"]] = JANUARY if m["month"] == "January 2027" else JANUARY.replace("January 2027", m["month"])
    for h in bulletin.history_links(CHARTS):
        pages[h["url"]] = JULY.replace("July 2026", h["month"])
    monkeypatch.setattr("shield.chief.refresh.HISTORY_MONTHS", 10)
    real_read = bulletin.read
    monkeypatch.setattr(bulletin, "read", lambda get, **kw: real_read(get, today=date(2026, 12, 27), **kw))
    pushes = []
    monkeypatch.setattr("shield.push.devices.devices", lambda: [1])
    monkeypatch.setattr("shield.push.notify.send_all", lambda payload, **kw: pushes.append(payload))
    kb, mem = get_kb(), get_memory()
    check_bulletin(kb, lambda url: (200, pages[url].encode()) if url in pages else (403, b""))  # December: blocked

    data = bulletin.load(kb)
    status = {m["month"]: m["final_status"] for m in data["months"]}
    assert status == {"December 2026": "not reachable (HTTP 403)", "January 2027": "read"}
    jan = next(s for s in bulletin.standing(data, "EB-2", "India", "2012-06-01") if s.month == "January 2027")
    assert (jan.cutoff, jan.current, jan.final_cutoff, jan.final_current) == ("2015-01-15", True, "2013-01-01", True)
    later = next(s for s in bulletin.standing(data, "EB-2", "India", "2016-03-01") if s.month == "January 2027")
    assert later.final_current is False

    text = "\n".join(i485.when_lines(date(2026, 12, 27), kb=kb))
    assert "Final Action Dates (when approval can happen): cutoff 2013-01-01 is after your date, so approval can happen." in text
    assert "not reachable (HTTP 403) on travel.state.gov" in text  # December: said, not guessed

    steps = bulletin.timeline(mem, "EB-2 India", 24, final=True)
    assert steps[-1].month == "January 2027" and steps[-1].cutoff == "2013-01-01"
    assert steps[-1].moved.endswith("since August 2026")  # December wasn't read: the jump isn't one month
    assert any(s.month == "July 2026" for s in steps)  # USCIS designated Final Action Dates that month
    assert "Final Action Dates by month" in "\n".join(i485.timeline_lines("how have the final action dates moved?"))

    over = i485.overview(date(2026, 12, 27), kb=kb, mem=mem)
    (pet,) = over["petitions"]
    assert pet["standing"][-1]["final_cutoff"] == "2013-01-01" and pet["final_timeline"][-1]["month"] == "January 2027"

    finals = [p for p in pushes if "Final Action Dates" in p["body"]]
    assert len(finals) == 1 and "EB-2" not in finals[0]["body"] and "India" not in finals[0]["body"]
    i485.notify_if_current(date(2026, 12, 28), kb)
    assert len([p for p in pushes if "Final Action Dates" in p["body"]]) == 1  # once per month
    asked = []
    check_bulletin(kb, lambda url: asked.append(url) or ((200, pages[url].encode()) if url in pages else (403, b"")))
    assert not [u for u in asked if "travel.state.gov" in u]  # January reused; December refused today: retried tomorrow
    assert bulletin.load(kb)["months"][-1]["final_action"]["2nd"]["INDIA"] == "2013-01-01"
    monkeypatch.setattr(bulletin, "read", lambda get, **kw: real_read(get, today=date(2026, 12, 28), **kw))
    asked.clear()
    check_bulletin(kb, lambda url: asked.append(url) or ((200, pages[url].encode()) if url in pages else (403, b"")))
    assert [u for u in asked if "travel.state.gov" in u] == [bulletin.dos_url("December 2026")]

    # travel.state.gov turns SHIELD away: you save the page in Safari and import it. Nothing is fetched.
    import plistlib

    december = DOS_JANUARY.replace("January 2027", "December 2026").replace("01JAN13", "01DEC12")
    with pytest.raises(ValueError, match="Final Action Dates table for January 2027"):
        bulletin.import_final(mem, kb, december.encode(), month="January 2027")
    with pytest.raises(ValueError, match="doesn't look like"):
        bulletin.import_final(mem, kb, b"<html>hello</html>")
    archive = plistlib.dumps({"WebMainResource": {"WebResourceData": december.encode(), "WebResourceTextEncodingName": "UTF-8",
                                                  "WebResourceURL": bulletin.dos_url("December 2026")}}, fmt=plistlib.FMT_BINARY)
    result = bulletin.import_final(mem, kb, archive, name="Visa Bulletin.webarchive")
    assert result["month"] == "December 2026" and result["table"]["2nd"]["INDIA"] == "2012-12-01" and result["added"]
    dec = next(m for m in bulletin.load(kb)["months"] if m["month"] == "December 2026")
    assert dec["final_status"] == "read" and dec["final_imported"] == "Visa Bulletin.webarchive"
    assert next(s for s in bulletin.timeline(mem, "EB-2 India", 24, final=True) if s.month == "December 2026").cutoff == "2012-12-01"
    monkeypatch.setattr(bulletin, "read", lambda get, **kw: real_read(get, today=date(2026, 12, 29), **kw))
    asked.clear()
    check_bulletin(kb, lambda url: asked.append(url) or ((200, pages[url].encode()) if url in pages else (403, b"")))
    assert not [u for u in asked if "travel.state.gov" in u]  # imported months are kept, not asked again
    assert "shield chief final-action" in i485.final_line(bulletin.Standing("March 2027", "Dates for Filing", "", None, "", final_status="not reachable (HTTP 403)"))



def test_final_action_table_in_other_layouts():
    """The State Department's markup varies: headings split by tags, header
    cells with <th> or none, a sentence mentioning a chart, no headings at all."""
    row = "<tr><td>{}</td><td>{}</td><td>01JAN21</td><td>{}</td><td>C</td><td>C</td></tr>"
    head = "<tr><th>&nbsp;</th><th>All Chargeability<br>Areas Except<br>Those Listed</th><th>CHINA-<br>mainland born</th><th>INDIA</th><th>MEXICO</th><th>PHILIPPINES</th></tr>"
    def table(india: str) -> str:
        return f"<table><tbody><tr><td colspan=6>&nbsp;</td></tr>{head}{row.format('1st', 'C', 'C')}{row.format('2nd', '01APR24', india)}</tbody></table>"
    title = "<title>Visa Bulletin For January 2027</title>"
    split = (title + "<p><b>A.</b> <span>FINAL ACTION DATES FOR EMPLOYMENT-</span><span>BASED PREFERENCE CASES</span></p>"
             + table("01JAN13") + "<p><b>B. DATES FOR FILING OF EMPLOYMENT-BASED VISA APPLICATIONS</b></p>"
             + "<p>Applicants should check the Final Action Dates for employment-based cases too.</p>" + table("15JAN15"))
    assert bulletin.final_action_table(split, "January 2027")["2nd"]["INDIA"] == "2013-01-01"
    bare = title + table("01JAN13") + table("15JAN15")  # no readable headings: Final Action is printed first
    assert bulletin.final_action_table(bare, "January 2027")["2nd"]["INDIA"] == "2013-01-01"
    assert bulletin.final_action_table(title + table("01JAN13"), "January 2027") == {}  # one table: can't tell which chart
    lines = bulletin.describe_page(split)
    assert lines[0].startswith("Page: Visa Bulletin For January 2027") and "Table 1 (4 rows) after:" in lines[1]
    assert "FINAL ACTION DATES FOR EMPLOYMENT" in lines[1] and "row labels: " in lines[3]
