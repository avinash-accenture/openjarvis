# ruff: noqa: E501
"""Fast path: common personal questions answered without the model."""

from __future__ import annotations

from datetime import date, datetime, time
from unittest.mock import MagicMock

import pytest

from shield.agents import fast_path
from shield.agents.fast_path import answer, date_range
from tests.tools.test_personal_data import TODAY

WED = date(2026, 11, 25)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("what are my events for tomorrow", (date(2026, 11, 26), date(2026, 11, 26))),
        ("what's on my calendar today?", (WED, WED)),
        ("my schedule on Friday", (date(2026, 11, 27), date(2026, 11, 27))),
        ("meetings next wednesday", (date(2026, 12, 2), date(2026, 12, 2))),
        ("plans this weekend", (date(2026, 11, 28), date(2026, 11, 29))),
        ("calendar this week", (WED, date(2026, 11, 29))),
        ("calendar next week", (date(2026, 11, 30), date(2026, 12, 6))),
        ("events in the next 3 days", (WED, date(2026, 11, 27))),
        ("appointments on December 3rd", (date(2026, 12, 3), date(2026, 12, 3))),
        ("events on dec 3", (date(2026, 12, 3), date(2026, 12, 3))),
        ("what about 2027-01-20", (date(2027, 1, 20), date(2027, 1, 20))),
        ("schedule the day after tomorrow", (date(2026, 11, 27), date(2026, 11, 27))),
    ],
)
def test_date_ranges(question, expected) -> None:
    span = date_range(question, WED)
    assert span is not None and span[:2] == expected


def test_calendar_question_is_answered_directly(calendar) -> None:
    result = answer("What are my events for tomorrow?", today=TODAY)
    assert result.intent == "calendar"
    assert result.text.startswith("There are 2 upcoming events tomorrow:")
    assert "- all day: Thanksgiving" in result.text
    assert "- 2p: Dentist at Main St Dental [e" in result.text
    assert len(result.sources) == 2


def test_empty_day(calendar) -> None:
    result = answer("what's on my calendar on Saturday?", today=TODAY)
    assert result.text == "You have nothing on your calendar on Sat."


def test_multi_day_range_groups_by_day(calendar) -> None:
    text = answer("calendar for the next 7 days", today=TODAY).text
    assert "Today:" in text and "Tomorrow:" in text
    assert "Mom's Birthday" in text


@pytest.mark.parametrize(
    "question",
    [
        "When is Priya's birthday?",
        "when is priya raman birthday",
        "birthday of Priya",
        "When's Priya's bday",
    ],
)
def test_birthday_by_name(calendar, question) -> None:
    result = answer(question, today=TODAY)
    assert result.intent == "special"
    assert result.text.startswith("Priya Raman's Birthday is on Saturday, April 10 [e")


def test_birthday_not_found(calendar) -> None:
    text = answer("When is Zebediah's birthday?", today=TODAY).text
    assert (
        text == "I couldn't find Zebediah's birthday in your calendar in the next year."
    )


def test_upcoming_birthdays(calendar) -> None:
    text = answer("any upcoming birthdays this month?", today=TODAY).text
    assert text.startswith("Coming up in the next 30 days:")
    assert "Mom's Birthday" in text


def test_latest_email_with_grounded_summary(mailbox) -> None:
    summarize = MagicMock(return_value="Your auto policy renews on January 3, 2027.")
    result = answer(
        "What did my latest email from Allstate say?", today=TODAY, summarize=summarize
    )
    assert result.intent == "mail" and result.sources == ["m101"]
    assert result.text.startswith(
        'Your latest email from allstate [m101]: "Insurance renewal for 2027"'
    )
    assert "Summary: Your auto policy renews on January 3, 2027." in result.text
    summarize.assert_called_once()


def test_latest_email_preview_without_summary(mailbox) -> None:
    text = answer("show me the last email from allstate", today=TODAY).text
    assert "Preview: Your auto policy renews on January 3, 2027. Premium $812." in text


def test_latest_email_none(mailbox) -> None:
    text = answer("read my latest email from Walgreens", today=TODAY).text
    assert text == "I found no email from walgreens in the last 180 days."


def test_unread_and_about(mailbox) -> None:
    unread = answer("Do I have any unread emails?", today=TODAY)
    assert "m101" in unread.sources and "m102" not in unread.sources
    about = answer("find emails about insurance renewal", today=TODAY)
    assert about.text.startswith("Emails about insurance renewal, newest first:")
    assert about.sources[:2] == ["m102", "m101"]


@pytest.mark.parametrize(
    "question",
    ["Who wrote Hamlet?", "Write a haiku about rain", "tell me a joke", ""],
)
def test_other_questions_go_to_the_agent(question) -> None:
    assert answer(question, today=TODAY) is None


def test_calendar_permission_problem_is_reported(monkeypatch) -> None:
    def denied(*a):
        raise PermissionError("Calendar access is not granted.")

    monkeypatch.setattr("shield.tools.personal_data.events_between", denied)
    result = answer("what do I have tomorrow", today=TODAY)
    assert result.intent == "error" and "not granted" in result.text


# ---------------------------------------------------------------------------
# Inside the personal agent
# ---------------------------------------------------------------------------


def test_agent_answers_without_calling_the_model(calendar) -> None:
    from shield.agents.personal import PersonalAssistantAgent

    engine = MagicMock()
    engine.generate.side_effect = AssertionError("the model must not be called")
    agent = PersonalAssistantAgent(engine, "qwen3.5:4b", tools=[])
    agent._now = lambda: datetime.combine(TODAY, time(8, 30))
    result = agent.run("What are my events for tomorrow?")
    assert result.metadata["fast_path"] == "calendar"
    assert "Dentist" in result.content and result.turns == 0


def test_agent_falls_back_to_the_model_for_other_questions() -> None:
    from shield.agents.personal import PersonalAssistantAgent

    engine = MagicMock()
    engine.generate.return_value = {"content": "391", "tool_calls": [], "usage": {}}
    result = PersonalAssistantAgent(engine, "m", tools=[]).run("Who wrote Hamlet?")
    assert result.content == "391"
    assert engine.generate.called


@pytest.mark.usefixtures("real_tool_policy")
def test_fast_path_respects_the_tool_allowlist(calendar) -> None:
    from shield.agents.personal import PersonalAssistantAgent
    from shield.security import tool_policy

    engine = MagicMock()
    engine.generate.return_value = {"content": "I cannot check.", "tool_calls": []}
    agent = PersonalAssistantAgent(engine, "m", tools=[])
    tool_policy.configure(True, ["think"])  # personal-data tools not allowed
    result = agent.run("events tomorrow")
    assert "fast_path" not in result.metadata
    assert engine.generate.called


def test_fast_path_can_be_switched_off(calendar, monkeypatch) -> None:
    from shield.agents.personal import PersonalAssistantAgent
    from shield.core import config as config_module

    cfg = config_module.ShieldConfig()
    cfg.agent.fast_path = False
    monkeypatch.setattr(config_module, "load_config", lambda *a, **k: cfg)
    assert (
        PersonalAssistantAgent(MagicMock(), "m", tools=[])._fast_path_enabled() is False
    )


def test_summary_must_be_grounded() -> None:
    from types import SimpleNamespace

    from shield.agents.personal import PersonalAssistantAgent

    engine = MagicMock()
    ref = SimpleNamespace(subject="Renewal", body="Your policy renews January 3, 2027.")
    agent = PersonalAssistantAgent(engine, "m", tools=[])
    engine.generate.return_value = {"content": "Your policy renews January 3, 2027."}
    assert agent._summarize_email(ref) == "Your policy renews January 3, 2027."
    engine.generate.return_value = {"content": "Your policy renews March 9, 2031."}
    assert agent._summarize_email(ref) is None


def test_module_has_no_model_dependency() -> None:
    assert "engine" not in fast_path.answer.__code__.co_varnames


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("What is 17 times 23?", "391"),
        ("whats 15% of 80", "12"),
        ("square root of 144", "12"),
        ("calculate 1,200 divided by 7", "171.428571"),
    ],
)
def test_arithmetic_is_answered_instantly(question, expected) -> None:
    result = answer(question, today=TODAY)
    assert result.intent == "math" and result.text == expected


@pytest.mark.parametrize(
    "question", ["what is 10 / 0", "what is 2**1000000", "import os", "is 7 plus 5 more than 11?"]
)
def test_not_arithmetic_or_unsafe_goes_elsewhere(question) -> None:
    from shield.agents.quick_math import solve

    assert solve(question) is None


def test_one_event_reads_as_a_sentence(monkeypatch) -> None:
    from types import SimpleNamespace

    event = SimpleNamespace(
        doc_id="cal-1",
        title="Fishing",
        content="",
        metadata={"start": "2026-11-29T16:30:00", "end": "2026-11-29T18:00:00", "location": "Bass Pro Shops, Sayreville, NJ", "all_day": False, "calendar": "Home"},
    )
    monkeypatch.setattr("shield.tools.personal_data.events_between", lambda a, b: [event])
    text = answer("what are my calendar events this Sunday", today=TODAY).text
    assert text.startswith("There is 1 upcoming event on Sun at 4:30p at Bass Pro Shops, Sayreville, NJ: Fishing [e")


def test_short_times_and_days() -> None:
    from shield.agents.fast_path import _short_day_label, _short_time

    assert _short_time(datetime(2026, 1, 1, 16, 30)) == "4:30p"
    assert _short_time(datetime(2026, 1, 1, 10, 0)) == "10a"
    assert _short_time(datetime(2026, 1, 1, 12, 0)) == "12p"
    assert _short_time(datetime(2026, 1, 1, 0, 15)) == "12:15a"
    assert _short_day_label(date(2026, 12, 6), date(2026, 12, 4)) == "on Sun"
    assert _short_day_label(date(2026, 12, 13), date(2026, 12, 4)) == "on Sun, Dec 13"
