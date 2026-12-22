# ruff: noqa: E501
"""Mail and calendar linked to about-me: senders by address or domain,
events by responsibility and place. Placeholders only."""

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from shield.ontology import links, live, school_days

TODAY = date(2026, 12, 21)  # a Monday
NOW = datetime(2026, 12, 21, 9, 0, tzinfo=ZoneInfo("America/New_York"))

ABOUT = """[me]
name = "Alex Example"

[[person]]
name = "Jordan Example"
relation = "spouse_of me"
email = "jordan.example@gmail.com"

[[person]]
name = "Maya Q Example"
relation = "child_of me"
teacher = "Ms. Lee, lee@lincoln.example.org"

[[school]]
name = "Lincoln Elementary"
relation = "Maya Q Example attends this"
email = "@lincoln.example.org"

[[organization]]
name = "Sunrise Dance Studio"
address = "12 Oak St, Springfield, NJ"

[[organization]]
name = "Maple Pediatrics"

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
    monkeypatch.setenv("SHIELD_HOME", str(tmp_path))
    monkeypatch.setattr(school_days, "_read_calendar", lambda s, e: [])
    (tmp_path / "about-me.toml").write_text(ABOUT)
    assert live.refresh(force=True, notify=False) == "loaded"
    return tmp_path


def _ref(n, sender, subject, days_ago=1):
    return SimpleNamespace(message_id=f"m{n}", row_id=n, sender=sender, subject=subject, account="Gmail",
                           received=datetime(2026, 12, 21, 8, 0, tzinfo=timezone.utc) - timedelta(days=days_ago),
                           unread=True, body="", body_available=False)


@pytest.fixture
def mail(monkeypatch):
    import shield.connectors.apple_mail_search as search

    box = [_ref(1, "office@lincoln.example.org", "Winter concert"), _ref(2, "lee@lincoln.example.org", "Reading log", 3),
           _ref(3, "jordan.example@gmail.com", "Dinner?", 2), _ref(4, "deals@shop.example.com", "Sale")]
    asked = []

    def fake(query="", *, sender="", account="", days_back=90, limit=10, search_bodies=False, unread_only=False):
        asked.append(sender)
        return [r for r in box if sender.lower() in r.sender][:limit]

    monkeypatch.setattr(search, "search_messages", fake)
    return asked


def test_sender_links_by_address_then_domain(home):
    jordan = links.link_sender("jordan.example@gmail.com")
    assert jordan.entities[0].name == "Jordan Example" and jordan.via == "sender address"
    school = links.link_sender("office@lincoln.example.org", "Lincoln Office")
    assert school.entities[0].name == "Lincoln Elementary" and school.via == "sender domain" and school.area == "school"
    assert links.link_sender("someone@mail.lincoln.example.org").entities[0].name == "Lincoln Elementary"
    assert not links.link_sender("x@notlincoln.example.org").found
    assert not links.link_sender("deals@shop.example.com").found


def test_who_follows_the_links(home):
    assert links.mail_senders("Maya's school") == ("Lincoln Elementary", ["@lincoln.example.org"])
    assert links.mail_senders("Maya's teacher") == ("Maya Q Example's teacher (Ms. Lee)", ["lee@lincoln.example.org"])
    assert links.mail_senders("my wife") == ("Jordan Example", ["jordan.example@gmail.com"])
    assert links.mail_senders("Maple Pediatrics") is None  # no address: search as before
    assert links.mail_senders("the bank") is None


def test_any_emails_from_the_school(home, mail):
    from shield.agents.fast_path import answer
    from shield.router.classify import classify

    assert classify("any emails from Maya's school?", now=NOW).intent == "mail.from"
    reply = answer("any emails from Maya's school?", today=TODAY, now=NOW)
    assert reply.text.startswith("Email from Lincoln Elementary in the last 30 days, newest first:")
    assert '"Winter concert" from office@lincoln.example.org — Lincoln Elementary' in reply.text
    assert '"Reading log"' in reply.text and "Dinner" not in reply.text
    assert mail == ["@lincoln.example.org"]


def test_latest_from_a_linked_person(home, mail):
    from shield.agents.fast_path import answer

    reply = answer("latest email from my wife", today=TODAY, now=NOW)
    assert 'Your latest email from Jordan Example [m3]: "Dinner?"' in reply.text


def test_about_me_leaves_mail_questions_alone(home):
    from shield.ontology.answers import answer

    assert answer("where does Maya go to school?", TODAY).text.startswith("Maya")
    assert answer("any emails from Maya's school?", TODAY) is None


def test_event_links_to_responsibility_place_and_address(home):
    link = links.link_event("Dance", "", date(2026, 12, 27))
    assert link.responsibility.title == "Maya dance class"
    assert link.place.name == "Sunrise Dance Studio" and link.address == "12 Oak St, Springfield, NJ"
    assert link.area == "activities" and [e.name for e in link.entities] == ["Maya Q Example", "Sunrise Dance Studio"]
    assert not links.link_event("Team sync").found
    assert links.link_event("Lunch with Jordan").entities[0].name == "Jordan Example"


def test_enrich_event_adds_the_address_only_when_missing(home):
    bare = SimpleNamespace(title="Dance", metadata={"start": "2026-12-27T11:00:00-05:00", "location": ""})
    links.enrich_event(bare)
    assert bare.metadata["location"] == "Sunrise Dance Studio, 12 Oak St, Springfield, NJ"
    assert bare.metadata["location_from"] == "about-me"
    assert bare.metadata["about"]["responsibility"] == "Maya dance class" and bare.metadata["about"]["area"] == "activities"
    placed = SimpleNamespace(title="Dance recital", metadata={"start": "2026-12-27T15:00:00-05:00", "location": "Town Hall, Springfield, NJ"})
    links.enrich_event(placed)
    assert placed.metadata["location"] == "Town Hall, Springfield, NJ" and "location_from" not in placed.metadata


def test_calendar_answer_shows_the_linked_address(home, monkeypatch):
    import shield.tools.personal_data as pd
    from shield.agents.fast_path import answer

    doc = SimpleNamespace(doc_id="apple_calendar:e1:2026-12-27", title="Dance",
                          metadata={"start": "2026-12-27T11:00:00-05:00", "end": "2026-12-27T12:00:00-05:00", "location": ""})
    monkeypatch.setattr(pd, "_events_between", lambda s, e: [links.enrich_event(doc)])
    import shield.agents.event_weather as ew

    monkeypatch.setattr(ew, "forecasts", lambda items, **k: {})
    reply = answer("what do I have on Sunday?", today=TODAY, now=NOW)
    assert "at Sunrise Dance Studio, 12 Oak St, Springfield, NJ: Dance" in reply.text


def test_suggestions_by_sender_name_only(home):
    found = links.suggest_senders([
        ("office@maplepeds.example.com", "Maple Pediatrics Front Desk"),
        ("office@lincoln.example.org", "Lincoln Elementary"),  # already linked
        ("random@shop.example.com", "Big Sale"),
    ])
    assert found == [{"who": "Maple Pediatrics", "value": "@maplepeds.example.com", "seen": "Maple Pediatrics Front Desk"}]


def test_email_values_are_contact_details(home):
    from shield.ontology import labels

    assert labels.mask("Write to lee@lincoln.example.org", purpose="lock_screen").blocked is False  # inside the teacher fact, not an email fact
    assert labels.mask("Jordan wrote from jordan.example@gmail.com", purpose="lock_screen").blocked


def test_links_command(home, monkeypatch):
    from click.testing import CliRunner

    import shield.connectors.apple_mail_search as search
    import shield.tools.personal_data as pd
    from shield.actions.store import get_store as actions
    from shield.cli.about_cmd import about

    monkeypatch.setattr(search, "recent_senders", lambda days: [
        ("office@lincoln.example.org", "Lincoln Elementary", 4), ("office@maplepeds.example.com", "Maple Pediatrics", 2)])
    doc = SimpleNamespace(doc_id="e1", title="Dance", metadata={"start": "2026-12-27T11:00:00-05:00", "location": ""})
    monkeypatch.setattr(pd, "_events_between", lambda s, e: [links.enrich_event(doc)])
    out = CliRunner().invoke(about, ["links"]).output
    assert "office@lincoln.example.org (4) -> Lincoln Elementary, school [by sender domain]" in out
    assert 'Maple Pediatrics -> Maple Pediatrics: email = "@maplepeds.example.com"' in out
    assert 'Dance: responsibility "Maya dance class"; Maya Q Example; at Sunrise Dance Studio; area: activities (address from about-me)' in out
    assert actions().list(["pending"]) == []
    out = CliRunner().invoke(about, ["links", "--propose"]).output
    [pending] = actions().list(["pending"])
    assert pending.payload["block"] == '[[fact]]\nwho = "Maple Pediatrics"\nattribute = "email"\nvalue = "@maplepeds.example.com"\n'
    assert "check it's really them" in pending.warnings[0]


def test_suggestions_skip_lookalikes_and_shared_senders(home):
    from shield.ontology.store import get_store

    store = get_store()
    store.entity("place", "Home")
    found = links.suggest_senders([
        ("store-news@mg.hardware.example.com", "The Home Hardware Store"),          # a shop, not your place "Home"
        ("photos@e.portraits.example.com", "Maya's Collection by Portrait Co"),  # uses her name; not her
        ("jordan.example2@gmail.com", "Jordan Example"),                   # a new address of hers
        ("lincoln-a1b2@parentsquare.com", "Lincoln Elementary via ParentSquare"),
        ("studio@ses.iclasspro.com", "SUNRISE DANCE STUDIO"),
    ], store)
    assert found == [
        {"who": "Jordan Example", "value": "jordan.example2@gmail.com", "seen": "Jordan Example"},
        {"who": "Lincoln Elementary", "value": "lincoln-a1b2@parentsquare.com", "seen": "Lincoln Elementary via ParentSquare"},
        {"who": "Sunrise Dance Studio", "value": "studio@ses.iclasspro.com", "seen": "SUNRISE DANCE STUDIO"},
    ]


def test_shared_service_needs_the_name_and_ignores_tags(home, monkeypatch):
    import shield.connectors.apple_mail_search as search

    path = home / "about-me.toml"
    path.write_text(path.read_text().replace('email = "@lincoln.example.org"',
                                             'email = ["@lincoln.example.org", "donotreply@parentsquare.com"]'))
    assert live.refresh(force=True, notify=False) == "loaded"
    ours = links.link_sender("donotreply+f02a-11@parentsquare.com", "Lincoln Elementary via ParentSquare")
    assert ours.entities[0].name == "Lincoln Elementary" and ours.via == "sender address and name"
    assert not links.link_sender("donotreply+9b-22@parentsquare.com", "Oak Ridge Middle via ParentSquare").found
    assert not links.link_sender("donotreply+9b-22@parentsquare.com").found  # no name: can't tell whose

    box = [_ref(5, "donotreply+aa@parentsquare.com", "Picture day"), _ref(6, "donotreply+bb@parentsquare.com", "Bake sale")]
    box[0].sender_name, box[1].sender_name = "Lincoln Elementary via ParentSquare", "Oak Ridge Middle via ParentSquare"
    asked = []
    monkeypatch.setattr(search, "search_messages", lambda q="", *, sender="", **k: (asked.append(sender), [r for r in box if sender in r.sender])[1])
    label, refs = links.search_linked("Maya's school")
    assert label == "Lincoln Elementary" and [r.subject for r in refs] == ["Picture day"]
    assert asked == ["@lincoln.example.org", "@parentsquare.com"]


def test_tagged_addresses_are_suggested_once(home):
    found = links.suggest_senders([
        ("donotreply+f02a-11@parentsquare.com", "Lincoln Elementary via ParentSquare"),
        ("donotreply+9b-22@parentsquare.com", "Lincoln Elementary via ParentSquare"),
    ])
    assert found == [{"who": "Lincoln Elementary", "value": "donotreply@parentsquare.com", "seen": "Lincoln Elementary via ParentSquare"}]


def test_links_command_says_when_the_file_did_not_load(home, monkeypatch):
    from click.testing import CliRunner

    import shield.connectors.apple_mail_search as search
    import shield.tools.personal_data as pd
    from shield.cli.about_cmd import about

    monkeypatch.setattr(search, "recent_senders", lambda days: [])
    monkeypatch.setattr(pd, "_events_between", lambda s, e: [])
    path = home / "about-me.toml"
    path.write_text(path.read_text().replace('email = "jordan.example@gmail.com"',
                                             'email = "jordan.example@gmail.com"\nemail = "second@gmail.com"'))
    out = CliRunner().invoke(about, ["links"]).output
    assert out.startswith("about-me.toml has a mistake, so your latest edits aren't in use yet (the previous version is):")
    assert 'email = ["a@x.org", "@y.org"]' in out


def test_word_forms_and_places_link_events(home):
    assert links._stem("swimming") == links._stem("swim") == links._stem("swimmer") == "swim"
    assert links._stem("dancing") == links._stem("dance")
    assert links.link_event("Maya dancing", "", date(2026, 12, 27)).responsibility.title == "Maya dance class"
    by_place = links.link_event("Holiday show", "Sunrise Dance Studio")
    assert by_place.responsibility.title == "Maya dance class" and by_place.address == "12 Oak St, Springfield, NJ"
    assert not links.link_event("Sunday brunch").found


def test_a_relatives_event_is_not_theirs(home):
    for title in ("Jordan Dad's birthday", "Jordan Example\u2019s mom 68th Birthday", "Jordan's dad's birthday"):
        link = links.link_event(title)
        assert link.found and link.entities == [] and link.area == "family", title
        assert link.relative.startswith("Jordan Example's "), title
    assert links.link_event("Jordan's birthday").entities[0].name == "Jordan Example"


def test_links_command_shows_an_event_once(home, monkeypatch):
    from click.testing import CliRunner

    import shield.connectors.apple_mail_search as search
    import shield.tools.personal_data as pd
    from shield.cli.about_cmd import about

    monkeypatch.setattr(search, "recent_senders", lambda days: [])
    docs = [SimpleNamespace(doc_id=f"e{i}", title=t, metadata={"start": "2027-01-03", "location": ""})
            for i, t in enumerate(["Jordan Dad's birthday", "Jordan Dad\u2019s birthday", "Jordan Dad's birthday", "Team sync"])]
    monkeypatch.setattr(pd, "_events_between", lambda s, e: [links.enrich_event(d) for d in docs])
    out = CliRunner().invoke(about, ["links"]).output
    assert out.count("Jordan Dad") == 1 and "Jordan Example's dad; area: family" in out
    assert "(1 other event didn't link to anything in about-me.)" in out
