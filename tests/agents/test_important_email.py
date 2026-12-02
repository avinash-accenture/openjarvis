# ruff: noqa: E501
"""'Any important email this morning?' and the out-of-rounds fallback."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest

from shield.connectors._stubs import Document

TZ = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 2, 10, 30, tzinfo=TZ)


def _doc(row, subject, sender, body, hours_ago, account="Personal Gmail"):
    return Document(
        doc_id=f"apple_mail:gmail:{row}",
        source="apple_mail",
        doc_type="email",
        title=subject,
        author=sender,
        participants=[sender],
        content=body,
        timestamp=NOW - timedelta(hours=hours_ago),
        metadata={"account": account, "unread": True, "sender_name": "", "mail_headers": {}},
    )


@pytest.fixture
def inbox(monkeypatch):
    docs = [
        _doc(11, "Action required: confirm your appointment", "office@dentist.example",
             "Please confirm your appointment on December 4 at 2:00 PM by replying to this email.", 2),
        _doc(12, "50% off everything this weekend", "deals@shop.example",
             "Sale! Unsubscribe here. Limited time offer on all items.", 1),
        _doc(13, "Lunch on Friday?", "priya@friend.example",
             "Hi Avi, are you free for lunch on Friday? Let me know.", 3),
    ]
    seen = {}

    class FakeConnector:
        def __init__(self, *a, **k):
            self._error = None

        def sync(self, since=None, **k):
            seen["since"] = since
            return iter([d for d in docs if d.timestamp >= since])

    monkeypatch.setattr("shield.connectors.apple_mail.AppleMailConnector", FakeConnector)
    return seen


def test_important_email_this_morning(inbox) -> None:
    from shield.agents.fast_path import answer

    result = answer("Any important email this morning?", today=NOW.date(), now=NOW)
    assert result.intent == "mail"
    assert inbox["since"] == NOW.replace(hour=0, minute=0, second=0, microsecond=0)
    assert result.text.startswith("3 emails arrived since midnight.")
    assert "confirm your appointment" in result.text and "[m11]" in result.text
    assert "50% off" not in result.text  # marketing is never important
    first = result.text.splitlines()[1]
    assert "appointment" in first  # action required comes first


def test_nothing_arrived(monkeypatch) -> None:
    from shield.agents.fast_path import answer

    class Empty:
        _error = None

        def sync(self, since=None, **k):
            return iter([])

    monkeypatch.setattr("shield.connectors.apple_mail.AppleMailConnector", lambda *a, **k: Empty())
    assert answer("anything important in my email today?", today=NOW.date(), now=NOW).text == "No email arrived today."


def test_mail_read_error_is_reported(monkeypatch) -> None:
    from shield.agents.fast_path import answer

    class Broken:
        _error = "Could not open the local Apple Mail database."

        def sync(self, since=None, **k):
            return iter([])

    monkeypatch.setattr("shield.connectors.apple_mail.AppleMailConnector", lambda *a, **k: Broken())
    result = answer("any urgent emails?", today=NOW.date(), now=NOW)
    assert result.intent == "error" and "Apple Mail database" in result.text


def _reply(content="", calls=()):
    return {
        "content": content,
        "tool_calls": [{"id": f"c{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(calls)],
        "usage": {},
        "finish_reason": "tool_calls" if calls else "stop",
    }


def test_out_of_rounds_answers_from_what_was_found() -> None:
    from shield.agents.personal import PersonalAssistantAgent
    from shield.core.types import ToolResult
    from shield.tools._stubs import BaseTool, ToolSpec

    class Search(BaseTool):
        tool_id = "search_email"

        @property
        def spec(self):
            return ToolSpec(name="search_email", description="search", parameters={})

        def execute(self, **params):
            return ToolResult(tool_name="search_email", content="[m42] Tue | From: bank@x.example | Subject: Card payment due Dec 5")

    engine = MagicMock()
    looping = [_reply(calls=[("search_email", {"query": "important"})])] * PersonalAssistantAgent.MAX_TURNS
    engine.generate.side_effect = [*looping, _reply("Your card payment is due Dec 5 [m42].")]
    agent = PersonalAssistantAgent(engine, "m", tools=[Search()])
    agent._fast_path_enabled = lambda: False
    result = agent.run("anything I should know from email?")
    assert result.content == "Your card payment is due Dec 5 [m42]."
    final_call = engine.generate.call_args_list[-1]
    assert "tools" not in final_call.kwargs
    assert "Card payment due" in final_call.args[0][1].content
