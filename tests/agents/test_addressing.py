# ruff: noqa: E501
"""Calling the assistant by name."""

from __future__ import annotations

import pytest

from shield.agents.addressing import strip_address
from shield.agents.personal import personal_rules


@pytest.mark.parametrize(
    ("said", "question"),
    [
        ("hey sam what is the weather this saturday", "What is the weather this saturday"),
        ("Hey, Sam. What is 17 times 23?", "What is 17 times 23?"),
        ("What's on tomorrow, Samantha?", "What's on tomorrow?"),
        ("okay Samantha remind me to call mum at 6pm", "Remind me to call mum at 6pm"),
        ("Hey Sammy whats 2+2", "Whats 2+2"),
        ("Samuel called me", "Samuel called me"),
        ("Email Sam that I'm late", "Email Sam that I'm late"),
        ("Sam?", "Sam?"),
    ],
)
def test_name_is_taken_off_the_question(said: str, question: str) -> None:
    assert strip_address(said) == question


def test_the_model_knows_its_name() -> None:
    assert personal_rules().startswith("You are Sam (also called Samantha)")


def test_maths_still_instant_when_addressed() -> None:
    import datetime as dt

    from shield.agents import fast_path

    answer = fast_path.answer(strip_address("Hey Sam, what is 17 times 23?"), today=dt.date(2026, 12, 2))
    assert answer is not None and answer.text == "391"
