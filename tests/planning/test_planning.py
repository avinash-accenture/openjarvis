# ruff: noqa: E501
"""Family planning: breaks from the school calendar, the wishlist, flight-price
watches and booking advice. Placeholder family and made-up prices."""

from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from shield.ontology import school_days
from shield.ontology.importer import import_file
from shield.ontology.store import OntologyStore
from shield.planning import answers, breaks, fares, plans, prefs

TODAY = date(2027, 1, 4)  # a Monday
SCHOOL = "Lincoln Elementary"

ABOUT = f'''
[me]
name = "Alex Example"
home_airport = ["EWR", "JFK"]
preferred_airline = ["United"]

[[person]]
name = "Jordan Example"
relation = "spouse_of me"

[[person]]
name = "Maya"
relation = "child_of me, child_of Jordan Example"
birthday = "2018-09-21"

[[school]]
name = "{SCHOOL}"
relation = "Maya attends this"
calendar = "{SCHOOL}"

[[wish]]
place = "Orlando"
airport = "MCO"
days = "4-7"
season = ["spring", "winter"]

[[wish]]
place = "Lake cabin"
days = "3-4"
season = ["long weekend", "summer"]

[[wish]]
place = "Cancun"
airport = "CUN"
country = "Mexico"
days = "5-7"
season = "spring"
'''


def _event(title: str, start: str, end: str = "", calendar: str = SCHOOL) -> SimpleNamespace:
    return SimpleNamespace(title=title, doc_id=f"{calendar}:{title}:{start}",
                           metadata={"start": start, "end": end or start, "all_day": True, "calendar": calendar})


EVENTS = [
    _event("MLK Day - No School", "2027-01-18", "2027-01-19"),
    _event("Half Day", "2027-02-03", "2027-02-04"),
    _event("Presidents' Day", "2027-02-15", "2027-02-16", calendar="US Holidays"),  # not the school's calendar
    _event("Spring Break", "2027-04-12", "2027-04-17"),
    _event("Last Day of School", "2027-06-18", "2027-06-19"),
    _event("First Day of School", "2027-09-08", "2027-09-09"),
    _event("Thanksgiving Recess", "2027-11-25", "2027-11-27"),
    _event("Winter Break", "2027-12-24", "2028-01-01"),
]


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / "about-me.toml"
    path.write_text(ABOUT)
    store = OntologyStore(tmp_path / "ontology.db")
    result = import_file(path, store)
    assert not result.errors, result.errors
    monkeypatch.setattr(school_days, "_read_calendar", lambda s, e: EVENTS)
    school_days.clear_cache()
    monkeypatch.setenv("SHIELD_PLANNING_DIR", str(tmp_path / "planning"))
    monkeypatch.setenv("SHIELD_RECORDS_DIR", str(tmp_path / "records"))
    monkeypatch.delenv("SHIELD_FLIGHT_KEY", raising=False)
    monkeypatch.setattr(fares.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1, stdout=""))
    return SimpleNamespace(store=store, path=path, fares=fares.FareStore())


def test_breaks_from_the_school_calendar(env) -> None:
    found = breaks.find(env.store, TODAY, events=EVENTS)
    got = [(b.kind, b.start.isoformat(), b.days) for b in found]
    assert got == [
        ("long weekend", "2027-01-16", 3),   # Sat-Mon holiday; the half day and another calendar's holiday don't count
        ("spring", "2027-04-10", 9),         # joined to both weekends
        ("summer", "2027-06-19", 81),        # last day of school to the first day
        ("thanksgiving", "2027-11-25", 4),
        ("winter", "2027-12-24", 10),
    ]
    assert found[1].name == "Spring Break" and "Sat Apr 10 to Sun Apr 18 (9 days)" in found[1].text()


def test_preferences_and_travellers(env) -> None:
    assert prefs.home_airports(env.store) == ["EWR", "JFK"] and prefs.airlines(env.store) == ["United"]
    t = prefs.travellers(env.store, TODAY)
    assert (t.adults, t.children, t.infants) == (2, 1, 0) and t.text() == "2 adults, 1 child"
    w = prefs.wishes(ABOUT)
    assert [x.place for x in w] == ["Orlando", "Lake cabin", "Cancun"]
    assert w[0].min_days == 4 and w[0].max_days == 7 and w[2].abroad and not w[1].flies
    assert w[0].line > 0


def test_about_me_edits_and_checks(env, tmp_path) -> None:
    text = prefs.set_me_key(ABOUT, "home_airport", ["LGA"])
    assert 'home_airport = ["LGA"]' in text and text.count("home_airport") == 1
    assert "home_airport" not in prefs.set_me_key(text, "home_airport", [])
    text = prefs.add_wish(ABOUT, {"place": "Denver", "airport": ["DEN"], "days": "5", "season": ["summer"], "notes": ""})
    assert prefs.wishes(text)[-1].place == "Denver" and prefs.wishes(text)[-1].min_days == 5
    with pytest.raises(ValueError, match="already"):
        prefs.add_wish(text, {"place": "denver"})
    with pytest.raises(ValueError, match="3-letter"):
        prefs.add_wish(ABOUT, {"place": "Somewhere", "airport": ["Orlando"]})
    text = prefs.remove_wish(text, "Lake cabin")
    assert [w.place for w in prefs.wishes(text)] == ["Orlando", "Cancun", "Denver"]
    with pytest.raises(ValueError, match="isn't on"):
        prefs.remove_wish(text, "Paris")
    bad = tmp_path / "bad.toml"
    bad.write_text(ABOUT + '\n[[wish]]\nplace = "X"\nairport = "Orlando"\nseason = "autumn"\n')
    errors = import_file(bad, OntologyStore(tmp_path / "o2.db")).errors
    assert any("3-letter" in e for e in errors) and any("season 'autumn'" in e for e in errors)


PAGE = {  # the shape of the service's answer, with made-up prices
    "best_flights": [
        {"flights": [{"airline": "Spirit", "departure_airport": {"id": "EWR"}}], "price": 612, "total_duration": 160},
        {"flights": [{"airline": "United", "departure_airport": {"id": "EWR"}}], "price": 689, "total_duration": 155},
    ],
    "other_flights": [
        {"flights": [{"airline": "Delta"}, {"airline": "Delta"}], "price": 655},
        {"flights": [{"airline": "JetBlue"}], "price": None},
    ],
    "price_insights": {"lowest_price": 612, "price_level": "typical", "typical_price_range": [580, 820]},
}


def _answer(price: int, level: str) -> bytes:
    page = json.loads(json.dumps(PAGE))
    page["best_flights"][0]["price"] = price
    page["price_insights"]["price_level"] = level
    return json.dumps(page).encode()


def test_watches_requests_and_parsing(env) -> None:
    found = breaks.find(env.store, TODAY, events=EVENTS)
    watch_list = fares.watches(found, prefs.wishes(ABOUT), ["EWR", "JFK"])
    assert [(w.brk.kind, w.wish.place, w.depart.isoformat(), w.ret.isoformat()) for w in watch_list] == [
        ("spring", "Orlando", "2027-04-10", "2027-04-16"), ("spring", "Cancun", "2027-04-10", "2027-04-16"),
        ("winter", "Orlando", "2027-12-24", "2027-12-30")]  # the lake cabin is a drive: no prices
    assert fares.watches(found, prefs.wishes(ABOUT), []) == []  # no home airport, nothing to price
    url = fares.request_url(watch_list[0], prefs.travellers(env.store, TODAY), key="secret-key-123")
    assert "departure_id=EWR%2CJFK" in url and "arrival_id=MCO" in url and "outbound_date=2027-04-10" in url
    assert "return_date=2027-04-16" in url and "adults=2" in url and "children=1" in url and "api_key=secret" in url
    assert "secret" not in fares.shown_url(url) and "Maya" not in url and "Example" not in url
    o = fares.parse(_answer(612, "typical"), watch_list[0], ["United"], "2027-01-04T09:00:00")
    assert (o.price, o.airline, o.stops, o.level, o.typical_low, o.typical_high) == (612, "Spirit", 0, "typical", 580, 820)
    assert (o.preferred_price, o.preferred_airline) == (689, "United")
    assert fares.parse(b'{"error": "Invalid API key."}', watch_list[0], [], "t").error == "Invalid API key."
    assert fares.parse(b"<html>", watch_list[0], [], "t").error == "the answer wasn't JSON"
    # only spring is within its watch window today; winter starts being watched in late June
    assert [w.brk.kind for w in fares.due(watch_list, env.fares, TODAY)] == ["spring", "spring"]


def test_checks_budget_advice_and_alerts(env, monkeypatch) -> None:
    from datetime import datetime

    found = breaks.find(env.store, TODAY, events=EVENTS)
    watch_list = fares.watches(found, prefs.wishes(ABOUT), ["EWR", "JFK"])
    t = prefs.travellers(env.store, TODAY)
    sent = []

    def get(url: str):
        sent.append(url)
        return 200, _answer(612, "typical")

    assert fares.check(watch_list, t, ["United"], env.fares, TODAY, get=get, key="") == [] and not sent  # no key, nothing sent
    env.fares.set_meta("budget", "1")
    done = fares.check(watch_list, t, ["United"], env.fares, TODAY, get=get, key="k" * 32)
    assert len(done) == 1 and len(sent) == 1  # the budget holds
    env.fares.set_meta("budget", "100")
    fares.check(watch_list, t, ["United"], env.fares, TODAY, get=get, key="k" * 32)
    assert len(sent) == 2  # the other spring watch; the first was checked today
    fares.check(watch_list, t, ["United"], env.fares, TODAY, get=get, key="k" * 32)
    assert len(sent) == 2  # weekly while it's early

    orlando = watch_list[0]
    advice = fares.advise(orlando, env.fares.history(orlando.id), TODAY)
    assert advice.status == "early" and "$612" in advice.headline
    assert "Best time to book (rule of thumb for spring): Jan 10 to Mar 11" == advice.window
    assert "United nonstop: $689 for all 3 (about $230 each); 2h 35m" in advice.details and "Typical for these dates: $580 to $820" in advice.details
    assert fares.alerts(watch_list, env.fares, TODAY) == []

    def observe(day: date, price: int, level: str) -> fares.Advice:
        env.fares.add(fares.parse(_answer(price, level), orlando, ["United"], datetime.combine(day, datetime.min.time()).isoformat()))
        return fares.advise(orlando, env.fares.history(orlando.id), day)

    assert observe(date(2027, 2, 20), 900, "high").status == "high"
    good = observe(date(2027, 2, 22), 560, "low")
    assert good.status == "good" and "below the typical range" in good.headline
    assert [w.wish.place for w, _ in fares.alerts(watch_list, env.fares, date(2027, 2, 22))] == ["Orlando"]
    assert fares.alerts(watch_list, env.fares, date(2027, 2, 23)) == []  # said once
    observe(date(2027, 2, 24), 520, "low")
    assert len(fares.alerts(watch_list, env.fares, date(2027, 2, 24))) == 1  # a further 5% drop is news
    assert observe(date(2027, 3, 25), 640, "typical").status == "book now"


def test_plan_in_words_and_background_tick(env, monkeypatch) -> None:
    monkeypatch.setenv("SHIELD_FLIGHT_KEY", "k" * 32)
    data = plans.build(TODAY, store=env.store, about_text=ABOUT, fare_store=env.fares, events=EVENTS)
    text = "\n".join(plans.lines(data))
    assert "Spring Break: Sat Apr 10 to Sun Apr 18 (9 days), in 13 weeks." in text
    assert "Orlando: 7 days, Apr 10 to Apr 16, fly EWR/JFK to MCO." in text
    assert "Lake cabin: 3 days, Jan 16 to Jan 18, drive." in text
    assert "Prices will be checked at the next check." in text and "Prices will be checked from Jun 27." in text
    assert "Documents: Trip abroad: add passports and visas to records" in text  # Cancun is abroad
    assert data["key"] and data["travellers"].text() == "2 adults, 1 child"

    monkeypatch.setattr(plans, "_store", lambda: env.store)
    real_wishes = prefs.wishes
    monkeypatch.setattr(plans.prefs, "wishes", lambda text=None: real_wishes(ABOUT))
    real_find = breaks.find
    monkeypatch.setattr(plans.breaks_mod, "find", lambda store, today, **kw: real_find(store, today, events=EVENTS))
    pushes = []
    calls = []
    monkeypatch.setattr(fares, "fetch", lambda url: calls.append(url) or (200, _answer(540, "low")))
    assert plans.tick(TODAY, push=lambda *a: pushes.append(a)) == 2 and len(calls) == 2
    assert pushes[0][0] == "Ready to book a school-break trip"
    assert not any(w in " ".join(pushes[0]) for w in ("Orlando", "Cancun", "MCO", "$", "Apr"))  # nothing on the lock screen
    assert plans.tick(TODAY, push=lambda *a: pushes.append(a)) == 0  # every 6 hours at most


def test_flight_prices_host_is_named_in_the_gate() -> None:
    from shield.security import egress

    d = egress.decide("serpapi.com")
    assert d.allowed and d.destination == "flight prices"



def test_break_names_and_summer_before_next_years_calendar(env) -> None:
    assert breaks.short_name("Spring Break - Schools Closed for Teachers & Students") == "Spring Break"
    assert breaks.short_name("Presidents' Day - Schools Closed") == "Presidents' Day"
    assert breaks.short_name("Martin Luther King Jr. Day - Schools Closed for Teachers & Students") == "Martin Luther King Jr. Day"
    assert breaks.short_name("Winter Break") == "Winter Break" and breaks.short_name("No School") == "No School"
    assert breaks.labor_day(2027) == date(2027, 9, 6)
    this_year_only = [e for e in EVENTS if "First Day" not in e.title] + [
        _event("Presidents' Day - Schools Closed", "2027-02-15", "2027-02-16")]
    found = breaks.find(env.store, TODAY, events=this_year_only)
    summer = next(b for b in found if b.kind == "summer")
    assert (summer.start, summer.end, summer.estimated) == (date(2027, 6, 19), date(2027, 9, 6), True)
    assert summer.text().endswith("to Mon Sep 6, estimated (80 days)")
    presidents = next(b for b in found if b.start == date(2027, 2, 13))
    assert presidents.name == "Presidents' Day" and not presidents.estimated



def test_sam_answers_about_breaks_trips_and_prices(env, monkeypatch) -> None:
    from shield.planning.answers import answer

    def ask(q: str, today: date = TODAY):
        return answer(q, today, store=env.store, about_text=ABOUT, fare_store=env.fares, events=EVENTS)

    assert ask("When is the next school break?") == (
        "The next school break is MLK Day: Sat Jan 16 to Mon Jan 18, 3 days, in 12 days. "
        "After that, Spring Break: Sat Apr 10 to Sun Apr 18.")
    assert ask("When is spring break?") == "Spring Break: Sat Apr 10 to Sun Apr 18, 9 days, in 13 weeks."
    assert ask("how long is summer break") == "Summer break: Sat Jun 19 to Tue Sep 7, 81 days, in 23 weeks."
    longs = ask("any long weekends coming up?")
    assert longs.startswith("Upcoming long weekends:") and "MLK Day" in longs and "Thanksgiving" in longs
    assert "Spring" not in longs
    listed = ask("list the school breaks this year")
    assert listed.count("\n- ") == 5
    ideas = ask("plan something for spring break")
    assert "Ideas from your wishlist:" in ideas and "- Orlando: 7 days, Apr 10 to Apr 16, fly to MCO." in ideas
    assert "- Cancun:" in ideas and "Lake cabin" not in ideas
    assert "Nothing on your wishlist suits it yet" in ask("what should we do for thanksgiving?")
    for q in ("Sam, can you check my wish list and tell me where I have plans for spring break?",
              "what are my plans for spring break?", "where are we going for spring break?",
              "any trip options for spring break?", "which places on my wishlist fit spring break?"):
        got = ask(q)
        assert "Ideas from your wishlist:" in got and "Orlando" in got and "Cancun" in got, q
    assert ask("when is spring break?") == "Spring Break: Sat Apr 10 to Sun Apr 18, 9 days, in 13 weeks."  # dates only

    # prices come from checks already stored: nothing is fetched while answering
    found = breaks.find(env.store, TODAY, events=EVENTS)
    watch = fares.watches(found, prefs.wishes(ABOUT), ["EWR", "JFK"])[0]
    env.fares.add(fares.parse(_answer(560, "low"), watch, ["United"], "2027-01-03T09:00:00"))
    deals = ask("any flight deals for spring break?")
    assert "Orlando: 7 days, Apr 10 to Apr 16, fly to MCO. Good time to book: $560 is below the typical range." in deals
    assert "Typical for those dates: $580 to $820." in deals and "Cancun" in deals and "Price checks are off" in deals
    one = ask("how much are flights to Orlando?")
    assert "Orlando" in one and "Cancun" not in one
    when = ask("When should I book flights for Thanksgiving?")
    assert when.startswith("Thanksgiving Recess is Thu Nov 25 to Sun Nov 28, 4 days")
    assert "Best time to book, by SHIELD's rule of thumb for thanksgiving: Aug 27 to Oct 11." in when
    # next year's calendar isn't out: Thanksgiving and Christmas are estimated
    late = ask("when should we book for thanksgiving", date(2027, 12, 1))
    assert late.startswith("Thanksgiving is Wed Nov 22 to Sun Nov 26 (estimated)") and "estimated: next year's" in late
    assert ask("what's on my travel wishlist?").startswith("Your travel wishlist has 3 places:")
    assert "I don't see memorial day" in ask("when is memorial day weekend break?")

    # not planning questions: other answers handle them
    for q in ("is there school on Monday?", "what's on my calendar tomorrow?", "when is Maya's bus?",
              "can I travel to Mexico in March?", "what's the weather this weekend?",
              "when does Maya's school reopen after the break?", "add school holiday party on the 23rd all day"):
        assert ask(q) is None, q


def test_fast_path_routes_planning_questions(env, monkeypatch) -> None:
    from shield.agents import fast_path
    from shield.planning import answers

    monkeypatch.setattr(answers, "answer", lambda q, today: "PLANS" if "spring break" in q else None)
    got = fast_path.answer("when is spring break?", today=TODAY)
    assert got is not None and got.text == "PLANS" and got.intent == "plans"


def test_plans_page_data_and_wishlist_api(env, monkeypatch) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from shield.ontology import aboutfile
    from shield.server import plans_routes

    data = plans.overview(TODAY, store=env.store, about_text=ABOUT, fare_store=env.fares, events=EVENTS)
    spring = next(p for p in data["plans"] if p["kind"] == "spring")
    assert (spring["name"], spring["days"], spring["book_from"], spring["book_by"]) == ("Spring Break", 9, "2027-01-10", "2027-03-11")
    assert [i["place"] for i in spring["ideas"]] == ["Orlando", "Cancun"]
    assert spring["ideas"][0]["advice"]["status"] == "not checked" and spring["ideas"][1]["issues"]
    assert data["travellers"]["text"] == "2 adults, 1 child" and data["airports"] == ["EWR", "JFK"]
    assert "Maya" not in str(data) and "Alex Example" not in str(data)  # no people's names on the page

    texts = {"about": ABOUT}
    monkeypatch.setattr(aboutfile, "read", lambda path=None: texts["about"])
    monkeypatch.setattr(aboutfile, "write", lambda text: texts.__setitem__("about", text))
    monkeypatch.setattr("shield.ontology.importer.import_file", lambda *a, **k: None)
    monkeypatch.setattr(plans, "overview", lambda: {"wishlist": [w.place for w in prefs.wishes(texts["about"])]})
    app = FastAPI()
    app.include_router(plans_routes.router)
    client = TestClient(app)
    got = client.post("/api/plans/wishlist", json={"place": "Denver", "airport": ["den"], "days": "5-7", "season": ["Summer"]})
    assert got.status_code == 200 and got.json()["wishlist"][-1] == "Denver"
    assert 'airport = ["DEN"]' in texts["about"] and 'season = ["summer"]' in texts["about"]
    assert client.post("/api/plans/wishlist", json={"place": "Denver"}).status_code == 422  # already there
    assert client.post("/api/plans/wishlist", json={"place": "X", "airport": ["Orlando"]}).status_code == 422
    assert client.post("/api/plans/wishlist", json={"place": "X", "season": ["autumn"]}).status_code == 422
    assert client.delete("/api/plans/wishlist", params={"place": "Lake cabin"}).json()["wishlist"] == ["Orlando", "Cancun", "Denver"]
    assert client.delete("/api/plans/wishlist", params={"place": "Paris"}).status_code == 422


def _leg(airline: str, dep: str, t1: str, arr: str, t2: str, minutes: int) -> dict:
    return {"airline": airline, "duration": minutes, "departure_airport": {"id": dep, "time": f"2027-04-10 {t1}"},
            "arrival_airport": {"id": arr, "time": f"2027-04-10 {t2}"}}


def test_nonstop_first_and_each_preferred_airline(env, tmp_path) -> None:
    found = breaks.find(env.store, TODAY, events=EVENTS)
    watch = fares.watches(found, prefs.wishes(ABOUT), ["EWR"])[0]
    page = {"best_flights": [
        {"flights": [_leg("JetBlue", "EWR", "08:15", "SJU", "12:20", 245)], "price": 1446, "total_duration": 245},
        {"flights": [_leg("JetBlue", "EWR", "06:00", "FLL", "09:05", 185), _leg("JetBlue", "FLL", "11:15", "SJU", "14:10", 175)],
         "layovers": [{"duration": 130, "id": "FLL", "name": "Fort Lauderdale"}], "price": 1135, "total_duration": 490},
        {"flights": [_leg("United", "EWR", "09:30", "SJU", "13:40", 250)], "price": 1597, "total_duration": 250},
        {"flights": [_leg("United", "EWR", "07:00", "IAD", "08:20", 80), _leg("United", "IAD", "10:00", "SJU", "14:00", 240)],
         "layovers": [{"duration": 100, "id": "IAD"}], "price": 1700},                         # dearer: not shown
        {"flights": [_leg("American", "EWR", "06:10", "MIA", "09:20", 190), _leg("American", "MIA", "21:30", "SJU", "00:30", 180)],
         "layovers": [{"duration": 730, "id": "MIA", "overnight": False}], "price": 1180, "total_duration": 1100},
        {"flights": [_leg("Delta", "EWR", "07:00", "ATL", "09:00", 120), _leg("United", "ATL", "10:00", "SJU", "13:00", 180)],
         "price": 1250},                                                                     # mixed: not "on United"
    ], "price_insights": {"price_level": "typical", "typical_price_range": [630, 1300]}}
    o = fares.parse(json.dumps(page).encode(), watch, ["United", "American", "Alaska"], "2027-01-04T09:00:00", seats=3)
    assert (o.price, o.airline, o.stops) == (1446, "JetBlue", 0)  # nonstop leads, even though a connection is cheaper
    best, united, american, alaska = o.picks
    assert (best["cheaper"]["price"], best["cheaper"]["via"]) == (1135, [{"id": "FLL", "minutes": 130, "overnight": False}])
    assert (united["price"], united["stops"], united["cheaper"]) == (1597, 0, None)
    assert (american["price"], american["stops"]) == (1180, 1) and alaska["price"] is None
    assert fares.fare_lines(o) == [
        "Nonstop on JetBlue: $1,446 for all 3 (about $482 each); leaves EWR 8:15 AM, lands 12:20 PM, 4h 05m",
        "With 1 stop on JetBlue: $1,135 for all 3 (about $378 each), $311 less; leaves EWR 6:00 AM, lands 2:10 PM,"
        " 8h 10m in all, change in FLL (2h 10m)",
        "United nonstop: $1,597 for all 3 (about $532 each); leaves EWR 9:30 AM, lands 1:40 PM, 4h 10m",
        "American, 1 stop (no nonstop): $1,180 for all 3 (about $393 each); leaves EWR 6:10 AM, lands 12:30 AM,"
        " 18h 20m in all, change in MIA (12h 10m)",
        "Alaska: no flights on these dates",
    ]
    # "American, United" in about-me is two airlines
    assert prefs._split(["American, United"]) == ["American", "United"]
    assert prefs._split(["Delta and JetBlue", "United/Alaska"]) == ["Delta", "JetBlue", "United", "Alaska"]
    assert fares._all_on({"airlines": ["United Airlines"]}, "United") and not fares._all_on({"airlines": ["United"]}, "American, United")
    # kept across a restart, and an older fares.db gains the new columns
    store = fares.FareStore(tmp_path / "f.db")
    store.add(o)
    assert fares.FareStore(tmp_path / "f.db").history(watch.id)[0].picks == o.picks
    import sqlite3
    old = tmp_path / "old.db"
    con = sqlite3.connect(old)
    con.executescript(fares._SCHEMA.replace("  error TEXT DEFAULT '',\n  picks TEXT DEFAULT '',\n  seats INTEGER\n", "  error TEXT DEFAULT ''\n"))
    con.close()
    fares.FareStore(old).add(o)
    # Sam says the options and when to book
    env.fares.add(o)
    got = answers.answer("any flight deals for spring break?", TODAY, store=env.store, about_text=ABOUT,
                         fare_store=env.fares, events=EVENTS)
    assert "Nonstop on JetBlue: $1,446 for all 3" in got and "With 1 stop on JetBlue: $1,135" in got and "United nonstop: $1,597" in got
    assert "Best time to book: Jan 10 to Mar 11." in got


def test_check_now_rechecks_recent_trips(env) -> None:
    from datetime import datetime

    found = breaks.find(env.store, TODAY, events=EVENTS)
    watch_list = fares.watches(found, prefs.wishes(ABOUT), ["EWR"])
    now = datetime(2027, 1, 4, 10, 0)
    for w in fares.due(watch_list, env.fares, TODAY, now=now):
        env.fares.add(fares.parse(_answer(612, "typical"), w, [], now.isoformat()))
    assert fares.due(watch_list, env.fares, TODAY, now=now) == []  # just checked
    assert [w.wish.place for w in fares.due(watch_list, env.fares, TODAY, now=now, every=True)] == ["Orlando", "Cancun"]


def _ready_page(united: int, level: str = "low", low: int = 1500, high: int = 2200) -> bytes:
    return json.dumps({"best_flights": [
        {"flights": [_leg("JetBlue", "EWR", "08:15", "MCO", "11:00", 165)], "price": 1446, "total_duration": 165},
        {"flights": [_leg("JetBlue", "EWR", "06:00", "BOS", "07:20", 80), _leg("JetBlue", "BOS", "09:00", "MCO", "12:10", 190)],
         "layovers": [{"duration": 100, "id": "BOS"}], "price": 1135, "total_duration": 370},
        {"flights": [_leg("United", "EWR", "09:30", "MCO", "12:15", 165)], "price": united, "total_duration": 165},
    ], "price_insights": {"price_level": level, "typical_price_range": [low, high]}}).encode()


def test_ready_to_book_card(env, monkeypatch) -> None:
    from shield.planning import ready

    found = breaks.find(env.store, TODAY, events=EVENTS)
    watch = fares.watches(found, prefs.wishes(ABOUT), ["EWR"])[0]  # Orlando, spring
    t = prefs.travellers(env.store, TODAY)

    def card(page: bytes, today=TODAY):
        env.fares.add(fares.parse(page, watch, ["United", "American"], f"{today.isoformat()}T09:00:00", seats=3))
        return ready.ready(watch, fares.advise(watch, env.fares.history(watch.id), today), env.fares, t, today)

    c = card(_ready_page(1500))  # United nonstop within 10% of the cheapest nonstop: your airline
    assert (c.tone, c.label) == ("good", "Nonstop on United, your airline ($54 more than JetBlue)")
    assert c.summary() == "Nonstop on United, your airline ($54 more than JetBlue): $1,500 for all 3 (about $500 each), Apr 10 to Apr 16."
    assert c.others == ["Cheapest nonstop: JetBlue, $1,446", "With 1 stop on JetBlue: $1,135, $365 less"]
    google, site = c.links
    assert site == {"label": "Book on united.com", "url": "https://www.united.com"}
    assert "Nonstop%20flights%20on%20United%20from%20EWR%20to%20MCO%20on%202027-04-10%20returning%202027-04-16" in google["url"]
    assert "for%202%20adults%20and%201%20child" in google["url"] and "Maya" not in google["url"]
    assert any("REAL ID" in i for i in c.checklist) and any("seats together for all 3" in i for i in c.checklist)
    assert c.book_by.isoformat() == "2027-03-11"

    c = card(_ready_page(1700))  # more than 10% dearer: the cheapest nonstop
    assert c.label == "Nonstop on JetBlue" and "United: $1,700, nonstop" in c.others

    # not worth it yet: a typical price, before the booking window
    assert card(_ready_page(1700, "typical", 1000, 1300)) is None
    adv = fares.advise(watch, env.fares.history(watch.id), TODAY)
    assert ready.waiting(watch, adv, env.fares, TODAY) == (
        "Orlando, Spring Break: nonstop $1,446 now. A Ready to book card appears if it drops to about $1,000"
        " (below the usual $1,000 to $1,300), or from Mar 11, when the booking window starts to close.")
    adv = fares.advise(watch, env.fares.history(watch.id), date(2027, 2, 1))
    assert "if it drops to about $1,150 (the middle of the usual $1,000 to $1,300)" in ready.waiting(watch, adv, env.fares, date(2027, 2, 1))
    assert "Not yet. Orlando, Spring Break: nonstop $1,446 now." in answers.answer(
        "should I book spring break?", TODAY, store=env.store, about_text=ABOUT, fare_store=env.fares, events=EVENTS)
    # inside the window and on the low side of usual
    feb = date(2027, 2, 1)
    c = card(_ready_page(1700, "typical", 1300, 1800), today=feb)
    assert c.tone == "window" and c.why.startswith("In the best time to book, and $1,446 is on the low side")

    # "Not now": hidden until the price is 5% lower
    ready.decide(env.fares, watch, "dismissed", 1446)
    assert card(_ready_page(1700, "typical", 1300, 1800), today=feb) is None
    cheaper = json.loads(_ready_page(1700, "typical", 1300, 1800))
    cheaper["best_flights"][0]["price"] = 1350
    assert card(json.dumps(cheaper).encode(), today=feb).choice["price"] == 1350

    # Sam
    def ask(q: str, today=feb) -> str:
        return answers.answer(q, today, store=env.store, about_text=ABOUT, fare_store=env.fares, events=EVENTS)

    got = ask("should I book spring break?")
    assert "Yes, book Orlando for Spring Break: Nonstop on JetBlue: $1,350 for all 3" in got and "Book by Mar 11." in got
    assert "Yes, book Orlando" in ask("anything ready to book?")
    assert ask("is it time to book flights for winter break?").count("Not yet") == 1

    # "I booked it": no card, no more checks for that break, Sam knows; undo brings it back
    ready.decide(env.fares, watch, "booked")
    assert ready.booked_place(env.fares, watch.brk.key) == "Orlando"
    assert card(json.dumps(cheaper).encode(), today=feb) is None
    spring = fares.watches(found, prefs.wishes(ABOUT), ["EWR"])
    assert [w.brk.kind for w in fares.due(spring, env.fares, feb, every=True)] == []
    assert ask("should I book spring break?").startswith("You've booked Orlando for Spring Break")
    ready.decide(env.fares, watch, "undo")
    assert ready.booked_place(env.fares, watch.brk.key) == ""

    # the page data and the API
    data = plans.overview(feb, store=env.store, about_text=ABOUT, fare_store=env.fares, events=EVENTS)
    assert [r["place"] for r in data["ready"]] == ["Orlando"] and data["ready"][0]["links"][0]["label"] == "Open in Google Flights"
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from shield.server import plans_routes

    monkeypatch.setattr(fares, "FareStore", lambda *a, **k: env.fares)
    monkeypatch.setattr(plans, "find_watch", lambda wid, **k: watch if wid == watch.id else None)
    monkeypatch.setattr(plans, "overview", lambda: {"ok": True})
    app = FastAPI()
    app.include_router(plans_routes.router)
    client = TestClient(app)
    assert client.post("/api/plans/decision", json={"watch": watch.id, "state": "booked"}).json() == {"ok": True}
    assert ready.booked_place(env.fares, watch.brk.key) == "Orlando"
    assert client.post("/api/plans/decision", json={"watch": "nope", "state": "booked"}).status_code == 422
    assert client.post("/api/plans/decision", json={"watch": watch.id, "state": "maybe"}).status_code == 422


def test_flexible_dates_inside_the_break(env) -> None:
    found = breaks.find(env.store, TODAY, events=EVENTS)
    watch = fares.watches(found, prefs.wishes(ABOUT), ["EWR"], env.fares)[0]  # Orlando, spring: Apr 10-18 break, 4-7 days
    assert (watch.depart.isoformat(), watch.ret.isoformat()) == ("2027-04-10", "2027-04-16")
    opts = fares.date_options(watch.brk, watch.wish, (watch.depart, watch.ret))
    assert [(a.isoformat(), b.isoformat()) for a, b in opts] == [
        ("2027-04-11", "2027-04-17"), ("2027-04-12", "2027-04-18"), ("2027-04-10", "2027-04-15"), ("2027-04-11", "2027-04-16")]
    assert all(watch.brk.start <= a and b <= watch.brk.end for a, b in opts)  # no school missed

    t = prefs.travellers(env.store, TODAY)
    prices = {"2027-04-11": 1290, "2027-04-12": 1510, "2027-04-15": 1400}
    sent = []

    def get(url: str):
        sent.append(url)
        page = json.loads(_ready_page(1700))
        ret = url.split("return_date=")[1][:10]
        dep = url.split("outbound_date=")[1][:10]
        page["best_flights"][0]["price"] = prices.get(dep if dep != "2027-04-10" else ret, 1446)
        return 200, json.dumps(page).encode()

    with pytest.raises(ValueError, match="Price checks are off"):
        fares.check_dates(watch, t, ["United"], env.fares, TODAY, get=get, key="")
    env.fares.add(fares.parse(_ready_page(1700), watch, ["United"], "2027-01-04T08:00:00", seats=3))
    done = fares.check_dates(watch, t, ["United"], env.fares, TODAY, get=get, key="k")
    assert len(done) == 4 == len(sent) and all("adults=2" in u for u in sent)
    rows = fares.date_results(watch, env.fares, TODAY)
    assert [(r["depart"], r["price"], r["current"]) for r in rows] == [
        ("2027-04-10", 1446, True), ("2027-04-11", 1290, False), ("2027-04-12", 1510, False),
        ("2027-04-10", 1400, False), ("2027-04-11", 1290, False)]
    # budget: only what's left is spent
    env.fares.set_meta("budget", str(env.fares.used_this_month(TODAY) + 2))  # two searches left
    assert len(fares.check_dates(watch, t, ["United"], env.fares, TODAY, get=get, key="k")) == 2
    with pytest.raises(ValueError, match="No searches left"):
        fares.check_dates(watch, t, ["United"], env.fares, TODAY, get=get, key="k")

    # use other dates: the trip is watched on them from now on; the default clears the choice
    fares.choose_dates(env.fares, watch.brk, watch.wish, date(2027, 4, 11), date(2027, 4, 17))
    moved = fares.watches(found, prefs.wishes(ABOUT), ["EWR"], env.fares)[0]
    assert (moved.depart.isoformat(), moved.ret.isoformat()) == ("2027-04-11", "2027-04-17")
    assert fares.advise(moved, env.fares.history(moved.id), TODAY).latest.price == 1290  # its price is already known
    data = plans.overview(TODAY, store=env.store, about_text=ABOUT, fare_store=env.fares, events=EVENTS)
    idea = next(i for p in data["plans"] if p["kind"] == "spring" for i in p["ideas"] if i["place"] == "Orlando")
    assert idea["depart"] == "2027-04-11" and idea["chosen_dates"] and any(r["current"] for r in idea["dates"])
    with pytest.raises(ValueError, match="isn't inside"):
        fares.choose_dates(env.fares, watch.brk, watch.wish, date(2027, 4, 9), date(2027, 4, 15))  # a school day
    fares.choose_dates(env.fares, watch.brk, watch.wish, date(2027, 4, 10), date(2027, 4, 16))
    assert env.fares.meta(fares._dates_key(watch.brk, watch.wish)) == ""


VEGAS = ABOUT + '''
[[wish]]
place = "Las Vegas"
airport = "LAS"
dates = "2027-03-12 to 2027-03-16"
flex = 1
'''


def _vegas_page(united: int, american: int) -> bytes:
    return json.dumps({"best_flights": [
        {"flights": [_leg("Spirit", "EWR", "06:00", "LAS", "08:50", 350)], "price": 690, "total_duration": 350},
        {"flights": [_leg("United", "EWR", "08:00", "LAS", "10:45", 345)], "price": united, "total_duration": 345},
        {"flights": [_leg("American", "JFK", "09:00", "LAS", "11:55", 355)], "price": american, "total_duration": 355},
    ], "price_insights": {"price_level": "typical", "typical_price_range": [700, 1100]}}).encode()


def test_trip_with_own_dates_and_miles(env) -> None:
    from shield.planning import miles

    wishes = prefs.wishes(VEGAS)
    vegas = wishes[-1]
    assert vegas.dated and (vegas.min_days, vegas.max_days, vegas.flex) == (5, 5, 1)
    found = breaks.find(env.store, TODAY, events=EVENTS, wishlist=wishes)
    trip = next(b for b in found if b.is_trip)
    assert (trip.name, trip.start.isoformat(), trip.end.isoformat()) == ("Las Vegas trip", "2027-03-11", "2027-03-17")
    assert [b.start for b in found] == sorted(b.start for b in found)  # in date order with the school breaks
    watch_list = fares.watches(found, wishes, ["EWR"], env.fares)
    vw = [w for w in watch_list if w.wish.place == "Las Vegas"]
    assert len(vw) == 1 and vw[0].brk is trip  # only on its own dates, never on a school break
    assert (vw[0].depart.isoformat(), vw[0].ret.isoformat()) == ("2027-03-12", "2027-03-16")
    assert not any(w.brk.is_trip and w.wish.place != "Las Vegas" for w in watch_list)  # other places stay on breaks
    # a day either side is offered as other dates; nothing outside the flex
    opts = fares.date_options(trip, vegas, (vw[0].depart, vw[0].ret))
    assert [(a.isoformat(), b.isoformat()) for a, b in opts] == [("2027-03-11", "2027-03-15"), ("2027-03-13", "2027-03-17")]
    assert fares.rule_for(trip.kind) == fares.rules()["trip"]

    # miles: links for both, the value once a price is noted
    t = prefs.travellers(env.store, TODAY)  # 2 adults, 1 child
    env.fares.add(fares.parse(_vegas_page(1050, 980), vw[0], ["United", "American"], "2027-01-04T09:00:00", seats=3))
    rows = {r["key"]: r for r in miles.options(vw[0], t, env.fares)}
    assert rows["united"]["cash"] == 1050 and rows["american"]["cash"] == 980 and rows["united"]["miles"] is None
    assert "united.com" in rows["united"]["link"] and "f=EWR" in rows["united"]["link"] and "at=1" in rows["united"]["link"]
    assert "aa.com" in rows["american"]["link"] and "searchType=Award" in rows["american"]["link"] and "adult=2" in rows["american"]["link"]
    miles.record(env.fares, vw[0], "united", 25000, 5.60)     # 75,000 + $16.80 for 3 -> (1050-16.8)/75000 = 1.38c
    miles.record(env.fares, vw[0], "American", 40000, 5.60)   # 120,000 -> (980-16.8)/120000 = 0.80c
    rows = {r["key"]: r for r in miles.options(vw[0], t, env.fares)}
    assert (rows["united"]["miles"], rows["united"]["cents"], rows["united"]["verdict"]) == (75000, 1.38, "miles")
    assert (rows["american"]["cents"], rows["american"]["verdict"]) == (0.8, "cash")
    text = "\n".join(miles.lines(vw[0], t, env.fares))
    assert "75,000 miles + $16.80 for all 3" in text and "a good use of miles" in text and "pay cash" in text
    with pytest.raises(ValueError, match="United and American only"):
        miles.record(env.fares, vw[0], "Delta", 20000)
    miles.record(env.fares, vw[0], "united", 0)  # cleared
    assert {r["key"]: r for r in miles.options(vw[0], t, env.fares)}["united"]["miles"] is None

    # the page data and the wishlist editor
    data = plans.overview(TODAY, store=env.store, about_text=VEGAS, fare_store=env.fares, events=EVENTS)
    p = next(x for x in data["plans"] if x["trip"])
    assert p["preferred"] == ["2027-03-12", "2027-03-16"] and p["ideas"][0]["place"] == "Las Vegas"
    assert len(p["ideas"][0]["miles"]) == 2
    assert prefs.check_wish({"place": "X", "dates": "March 12"}) == ['dates should look like "2027-03-12 to 2027-03-16"']
    added = prefs.add_wish(ABOUT, {"place": "Las Vegas", "airport": ["LAS"], "dates": "2027-03-12 to 2027-03-16", "flex": 2})
    assert 'dates = "2027-03-12 to 2027-03-16"' in added and "flex = 2" in added and prefs.wishes(added)[-1].flex == 2


def test_check_price_now(env) -> None:
    wishes = prefs.wishes(VEGAS)
    found = breaks.find(env.store, TODAY, events=EVENTS, wishlist=wishes)
    w = next(x for x in fares.watches(found, wishes, ["EWR"], env.fares) if x.wish.place == "Las Vegas")
    t = prefs.travellers(env.store, TODAY)
    sent = []

    def get(url):
        sent.append(url)
        return 200, _vegas_page(1050, 980)

    with pytest.raises(ValueError, match="Price checks are off"):
        fares.check_now(w, t, ["United"], env.fares, TODAY, get=get, key="")
    obs = fares.check_now(w, t, ["United"], env.fares, TODAY, get=get, key="k")
    assert obs.price == 690 and len(sent) == 1 and "outbound_date=2027-03-12" in sent[0]
    fares.check_now(w, t, ["United"], env.fares, TODAY, get=get, key="k")  # again at once: you asked, so it runs
    assert len(sent) == 2 and len(env.fares.history(w.id)) == 2
    import dataclasses
    far = dataclasses.replace(w, depart=TODAY.replace(year=2028), ret=TODAY.replace(year=2028, day=9))
    with pytest.raises(ValueError, match="that far ahead"):
        fares.check_now(far, t, ["United"], env.fares, TODAY, get=get, key="k")
    env.fares.set_meta(f"booked:{w.brk.key}", "Las Vegas")
    with pytest.raises(ValueError, match="booked"):
        fares.check_now(w, t, ["United"], env.fares, TODAY, get=get, key="k")
    env.fares.set_meta(f"booked:{w.brk.key}", "")
    env.fares.set_meta("budget", str(env.fares.used_this_month(TODAY)))
    with pytest.raises(ValueError, match="No searches left"):
        fares.check_now(w, t, ["United"], env.fares, TODAY, get=get, key="k")
    assert len(sent) == 2


def test_briefing_flight_deals(env) -> None:
    from datetime import datetime

    from shield.agents.briefing_builder import build_briefing

    wishes = prefs.wishes(VEGAS)
    found = breaks.find(env.store, TODAY, events=EVENTS, wishlist=wishes)
    w = next(x for x in fares.watches(found, wishes, ["EWR"], env.fares) if x.wish.place == "Las Vegas")

    def lines(today=TODAY, remember=True):
        data = plans.build(today, store=env.store, about_text=VEGAS, fare_store=env.fares, events=EVENTS)
        return [x for x in plans.briefing_lines(today, data, env.fares, remember=remember) if "Las Vegas" in x]

    assert lines() == []  # nothing checked, window not opening
    env.fares.add(fares.parse(_vegas_page(1050, 980), w, ["United"], "2027-01-02T09:00:00", seats=3))  # $690 best
    page = json.loads(_vegas_page(1050, 980))
    page["best_flights"][0]["price"] = 620
    env.fares.add(fares.parse(json.dumps(page).encode(), w, ["United"], "2027-01-04T07:00:00", seats=3))
    got = lines()
    assert len(got) == 1 and "dropped to $620 for all 3, from $690, the lowest SHIELD has seen" in got[0]
    assert "Flights to Las Vegas for your Mar 12 trip" in got[0]
    # a drop checked long ago isn't news
    assert lines(TODAY + timedelta(days=3)) == []
    # the best time to book opens: said that day (60 days before Mar 11 = Jan 10)
    opening = lines(date(2027, 1, 10))
    assert opening and "best time to book Las Vegas for your Mar 12 trip starts today and runs to Feb 18" in opening[0]
    assert "Latest price: $620 for all 3" in opening[0]

    # in the spoken briefing, after the calendar; written report has it too
    b = build_briefing({"mail": [], "calendar": [], "travel": got}, now=datetime(2027, 1, 4, 9, 10))
    assert "Flight deals. Flights to Las Vegas" in b.spoken and b.spoken.endswith("That's your briefing.")
    assert "## Flight deals" in b.report_markdown and not b.issues
    assert "Flight deals" not in build_briefing({"mail": [], "calendar": []}, now=datetime(2027, 1, 4, 9, 10)).spoken


def test_mark_break_booked_by_hand(env, monkeypatch) -> None:
    from shield.server import plans_routes

    data = plans.build(TODAY, store=env.store, about_text=ABOUT, fare_store=env.fares, events=EVENTS)
    monkeypatch.setattr("shield.planning.plans.build", lambda *a, **k: data)
    key = data["plans"][0].brk.key
    plans_routes._set_booked(key, "Las Vegas")
    assert env.fares.meta(f"booked:{key}") == "Las Vegas"
    plans_routes._set_booked(key, "")
    assert env.fares.meta(f"booked:{key}") == ""
    with pytest.raises(ValueError, match="isn't on your plans"):
        plans_routes._set_booked("spring:1999-01-01", "X")
