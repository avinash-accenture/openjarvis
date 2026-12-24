"""Instant small-talk replies, and what they must leave alone."""

from __future__ import annotations

from datetime import date

import pytest

from shield.agents.smalltalk import reply


@pytest.mark.parametrize("text", [
    "Oh my goodness, that's cool!", "thanks", "Thank you so much, Sam", "awesome",
    "that's awesome, thank you", "you're the best", "wow", "good job", "well done", "perfect!",
    "hi Sam", "good morning", "good night", "bye", "ok thanks", "nice one", "love it",
])
def test_small_talk_gets_an_instant_reply(text):
    assert reply(text), text


@pytest.mark.parametrize("text", [
    "yes", "ok", "sure", "yep do it",  # may answer a question Sam asked
    "great, send it", "perfect, add it to the calendar", "thanks, now remind me at 5",
    "is that correct", "is that cool?", "what's cool to do this weekend",
    "good morning, what's on my calendar today", "nice weather tomorrow?",
    "thank you for the briefing, what about Maya's bus", "hello can you check my email",
])
def test_requests_and_questions_are_left_alone(text):
    assert reply(text) is None, text


def test_kinds_and_fast_path():
    from shield.agents import fast_path

    assert reply("thank you") in ("You're welcome!", "Happy to help.", "Any time.")
    assert reply("good night Sam").startswith("Good night")
    assert reply("good morning").startswith("Good morning")
    found = fast_path.answer("Oh my goodness, that's cool!", today=date(2026, 12, 24))
    assert found is not None and found.intent == "chat"
