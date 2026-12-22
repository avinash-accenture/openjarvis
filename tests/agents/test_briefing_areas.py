# ruff: noqa: E501
"""The morning briefing, grouped by life area. Placeholders only."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from shield.agents.briefing_builder import build_briefing

NOW = datetime(2026, 12, 22, 7, 0, tzinfo=ZoneInfo("America/New_York"))  # a Tuesday


def _mail(doc_id, sender, subject, area="", about=""):
    return {"doc_id": doc_id, "sender": sender, "sender_name": about or sender, "subject": subject,
            "received": "2026-12-21T18:00:00-05:00", "category": "ACTION", "status": "personal",
            "note": "", "preview": "", "area": area, "about": about}


PAYLOAD = {
    "mail": [
        _mail("m1", "office@lincoln.example.org", "Winter concert photos", "school", "Lincoln Elementary"),
        _mail("m2", "billing@power.example.com", "Your bill is ready"),
    ],
    "mail_stats": {"in_window": 2},
    "calendar": [
        {"doc_id": "e1", "title": "Dance", "start": "2026-12-23T16:00:00-05:00", "end": "", "all_day": False,
         "location": "Sunrise Dance Studio", "area": "activities", "responsibility": "Maya dance class"},
        {"doc_id": "e2", "title": "Team sync", "start": "2026-12-22T10:00:00-05:00", "end": "", "all_day": False,
         "location": "", "area": ""},
    ],
    "area_items": [
        {"area": "school", "day": "2026-12-24", "title": "Maya: no school (Winter break)", "time": "", "kind": "special_day"},
        {"area": "activities", "day": "2026-12-23", "title": "Maya dance class", "time": "16:00", "kind": "responsibility", "place": "Sunrise Dance Studio"},
        {"area": "school", "day": "2026-12-22", "title": "Pay school lunch account", "time": "", "kind": "responsibility"},
    ],
}


def test_areas_come_first_in_order_and_nothing_is_said_twice():
    spoken = build_briefing(PAYLOAD, now=NOW, honorific="").spoken
    by_area = spoken.index("By area.")
    school, activities = spoken.index("School."), spoken.index("Activities.")
    assert by_area < school < activities < spoken.index("In the last 24 hours")
    assert "Today: Pay school lunch account." in spoken
    assert "Thursday: Maya: no school (Winter break)." in spoken
    assert "From Lincoln Elementary" in spoken[school:activities]
    assert "Tomorrow, 4:00 PM: Dance, at Sunrise Dance Studio." in spoken
    assert "Maya dance class" not in spoken  # the calendar event already says it
    assert spoken.count("Winter concert photos") == 1
    assert "Besides those above, here is the 1 that matters most." in spoken
    assert "Your bill is ready" in spoken and "Team sync" in spoken


def test_without_areas_the_briefing_is_unchanged():
    plain = {k: v for k, v in PAYLOAD.items() if k != "area_items"}
    plain = {**plain, "mail": [{**m, "area": ""} for m in plain["mail"]],
             "calendar": [{**e, "area": ""} for e in plain["calendar"]]}
    spoken = build_briefing(plain, now=NOW, honorific="").spoken
    assert "By area." not in spoken
    assert spoken == build_briefing(PAYLOAD, now=NOW, honorific="", by_area=False).spoken.replace("By area. ", "")


def test_all_mail_under_areas_skips_the_mail_section():
    payload = {**PAYLOAD, "mail": PAYLOAD["mail"][:1], "mail_stats": {"in_window": 1}}
    spoken = build_briefing(payload, now=NOW, honorific="").spoken
    assert "In the last 24 hours" not in spoken and "No new email" not in spoken


def test_briefing_items_from_about_me(tmp_path, monkeypatch):
    from shield.ontology import areas, live, school_days

    monkeypatch.setenv("SHIELD_HOME", str(tmp_path))
    monkeypatch.setattr(school_days, "_read_calendar", lambda s, e: [])
    school_days.clear_cache()
    (tmp_path / "about-me.toml").write_text("""[me]
name = "Alex Example"

[[person]]
name = "Maya Q Example"
relation = "child_of me"

[[school]]
name = "Lincoln Elementary"
relation = "Maya Q Example attends this"

[[special_day]]
date = "2026-12-24"
name = "Winter break"
who = "Maya Q Example"
no_school = true

[[responsibility]]
title = "Meet Maya at the bus"
owner = "me"
area = "school"
cadence = "weekdays"
time = "15:25"

[[responsibility]]
title = "Maya dance class"
owner = "me"
area = "activities"
cadence = "weekly"
days = "Wed"
time = "16:00"
""")
    assert live.refresh(force=True, notify=False) == "loaded"
    items = areas.briefing_items(date(2026, 12, 22), date(2026, 12, 24))
    assert {(i["area"], i["day"], i["title"]) for i in items} == {
        ("school", "2026-12-24", "Maya: no school (Winter break)"),
        ("activities", "2026-12-23", "Maya dance class"),
    }  # the everyday bus is a reminder, not briefing news
    school_days.clear_cache()
