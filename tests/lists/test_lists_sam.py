# ruff: noqa: E501
"""Sam answers list questions instantly, and never from an email's words."""

from datetime import date, datetime

from shield.actions import context
from shield.agents import fast_path
from shield.agents.briefing_builder import build_briefing

TODAY = date(2026, 12, 11)


def test_sam_answers_costco_question(store):
    store.add("Costco", ["milk", "paper towels"])
    found = fast_path.answer("what do I need to buy from Costco?", today=TODAY)
    assert found.intent == "lists"
    assert found.text == "From Costco you need 2 things: milk and paper towels."


def test_sam_adds_before_the_action_rule(store):
    # "add ..." normally goes to the model to propose an action; list adds
    # are SHIELD's own data and happen at once.
    found = fast_path.answer("add bananas to Trader Joe's", today=TODAY)
    assert found.text == "Added bananas to Trader Joe's."
    assert fast_path.answer("add lunch with Bob to my calendar on Friday", today=TODAY) is None


def test_no_list_changes_after_reading_email(store):
    token = context.start_turn("add milk to costco")
    context.note_tool("get_email")
    try:
        assert fast_path._lists_answer("add milk to costco") is None
    finally:
        context.end_turn(token)
    assert store.items() == []


def test_briefing_mentions_waiting_approval():
    payload = {
        "mail": [],
        "mail_stats": {},
        "calendar": [],
        "special_events": [],
        "waiting": [{"id": "a1", "summary": "Add 'Dentist' on Fri Dec 18, 3:00 PM"}],
    }
    brief = build_briefing(payload, now=datetime(2026, 12, 11, 7, 0))
    assert "One action is waiting for your approval: Add 'Dentist' on Fri Dec 18" in brief.spoken
    assert "## Waiting for your approval" in brief.report_markdown
