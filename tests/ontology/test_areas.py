# ruff: noqa: E501
"""Life areas: one view of an area's special days, responsibilities,
linked events and mail. Placeholders only."""

from datetime import date, datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from shield.ontology import areas, live, school_days

TODAY = date(2026, 12, 21)  # a Monday
NOW = datetime(2026, 12, 21, 9, 0, tzinfo=ZoneInfo("America/New_York"))

ABOUT = """[me]
name = "Alex Example"

[[person]]
name = "Maya Q Example"
relation = "child_of me"

[[school]]
name = "Lincoln Elementary"
relation = "Maya Q Example attends this"
email = "@lincoln.example.org"
school_end = { time = "15:10", days = "Mon-Fri" }

[[organization]]
name = "Sunrise Dance Studio"
address = "12 Oak St, Springfield, NJ"

[[fact]]
who = "Maya Q Example"
attribute = "bus_dropoff"
time = "15:35"
days = "Mon-Fri"

[[special_day]]
date = "2026-12-24"
to = "2027-01-01"
name = "Winter break"
who = "Maya Q Example"
no_school = true

[[responsibility]]
title = "Meet Maya at the bus"
owner = "me"
for = "Maya Q Example"
area = "school"
cadence = "weekdays"
time = "15:25"

[[responsibility]]
title = "Pay school lunch account"
owner = "me"
area = "school"
cadence = "once"
due = "2026-12-22"

[[responsibility]]
title = "Maya dance class"
owner = "me"
for = "Maya Q Example"
area = "activities"
cadence = "weekly"
days = "Sun"
time = "11:00"
place = "Sunrise Dance Studio"
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    import shield.connectors.apple_mail_search as search
    import shield.tools.personal_data as pd
    from shield.ontology import links

    monkeypatch.setenv("SHIELD_HOME", str(tmp_path))
    monkeypatch.setattr(school_days, "_read_calendar", lambda s, e: [])
    school_days.clear_cache()
    (tmp_path / "about-me.toml").write_text(ABOUT)
    assert live.refresh(force=True, notify=False) == "loaded"
    mail = [SimpleNamespace(message_id="m1", row_id=1, sender="office@lincoln.example.org", sender_name="Lincoln Office",
                            subject="Winter concert", account="Gmail", unread=True,
                            received=datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc))]
    monkeypatch.setattr(search, "search_messages", lambda q="", *, sender="", **k: [r for r in mail if sender in r.sender])
    events = [SimpleNamespace(doc_id="e1", title="Dance", metadata={"start": "2026-12-27T11:00:00", "location": ""}),
              SimpleNamespace(doc_id="e2", title="Team sync", metadata={"start": "2026-12-22T10:00:00", "location": ""})]
    monkeypatch.setattr(pd, "_events_between", lambda s, e: [links.enrich_event(d) for d in events
                                                            if s <= date.fromisoformat(d.metadata["start"][:10]) <= e])
    yield tmp_path
    school_days.clear_cache()


def _store():
    from shield.ontology.store import get_store

    return get_store()


def test_find_area_by_key_or_description(home):
    store = _store()
    assert areas.find_area("school", store) == "school"
    assert areas.find_area("the kids' dance", store) == "activities"  # "dance" in its description
    assert areas.find_area("swimming", store) == "activities"
    assert areas.find_area("Maya", store) is None


def test_school_this_week(home):
    text = areas.answer("what's going on with school this week?", TODAY)
    assert text.splitlines()[0] == "School, today to Sun Dec 27:"
    assert "- Thu Dec 24: Maya: no school (Winter break)" in text
    assert "- Fri Dec 25: Maya: no school (Winter break)" in text
    assert "- Meet Maya at the bus: 5 days, 3:25 PM" in text
    assert "- Tomorrow: Pay school lunch account" in text
    assert '- Yesterday: "Winter concert" from Lincoln Elementary [m1]' in text
    assert "Dance" not in text and "Team sync" not in text


def test_activities_shows_the_linked_event(home):
    text = areas.answer("anything new for activities?", TODAY)
    assert "- Sun Dec 27 11:00 AM: Maya dance class at Sunrise Dance Studio" in text
    assert "- Sun Dec 27 11:00 AM: Dance @ Sunrise Dance Studio, 12 Oak St, Springfield, NJ" in text
    assert "Winter break" not in text


def test_nothing_in_an_area(home):
    assert areas.answer("what's happening with finance next week?", TODAY).startswith("Nothing for finance Mon Dec 28 to Sun Jan 3")


def test_sam_and_the_router(home):
    from shield.agents.fast_path import answer
    from shield.router.classify import classify

    assert classify("what's going on with school this week?", now=NOW).intent == "about.area"
    assert answer("school stuff tomorrow", today=TODAY, now=NOW).text.startswith("School, tomorrow:")
    assert classify("what's going on with Maya this week?", now=NOW).intent != "about.area"


def test_area_command(home):
    from click.testing import CliRunner

    from shield.cli.about_cmd import about

    listing = CliRunner().invoke(about, ["area"]).output
    assert "school: School, homework, events, buses\n  people and places: Lincoln Elementary\n" in listing
    out = CliRunner().invoke(about, ["area", "dance", "--days", "7"]).output
    assert out.startswith("Activities,") and "Maya dance class" in out


def test_areas_api(home, monkeypatch):
    pytest.importorskip("fastapi")
    from unittest.mock import MagicMock

    from fastapi.testclient import TestClient

    import shield.tools.personal_data as pd
    from shield.core.config import ShieldConfig
    from shield.server.app import create_app

    monkeypatch.setattr(pd, "today_local", lambda: TODAY)
    engine = MagicMock()
    engine.list_models.return_value = ["m"]
    cfg = ShieldConfig()
    cfg.analytics.enabled = cfg.traces.enabled = cfg.security.enabled = False
    key = "shield_sk_" + "k" * 40
    client = TestClient(create_app(engine, "m", config=cfg, api_key=key))
    auth = {"Authorization": f"Bearer {key}"}

    assert client.get("/api/areas").status_code == 401
    body = client.get("/api/areas", headers=auth).json()
    assert body["today"] == "2026-12-21" and body["about_me"] is True
    names = [a["area"] for a in body["areas"]]
    assert names[:2] == ["school", "activities"]  # areas with something in them first
    school = body["areas"][0]
    assert school["members"] == ["Lincoln Elementary"] and not school["empty"]
    assert {"day": "2026-12-24", "who": "Maya", "text": "No school (Winter break)"} in school["special_days"]
    assert school["mail"][0]["subject"] == "Winter concert" and school["mail"][0]["who"] == "Lincoln Elementary"
    assert [r["title"] for r in school["responsibilities"]] == ["Meet Maya at the bus", "Pay school lunch account"]
    activities = body["areas"][1]
    assert activities["events"][0]["title"] == "Dance" and activities["events"][0]["responsibility"] == "Maya dance class"
    assert all(a["empty"] for a in body["areas"][2:])

    one = client.get("/api/areas/dance", headers=auth).json()
    assert one["area"] == "activities" and one["description"].startswith("Classes")
    assert client.get("/api/areas/nonsense", headers=auth).status_code == 404
