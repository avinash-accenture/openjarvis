"""Regression tests for tool selection during ``shield serve`` startup."""

from __future__ import annotations

import pytest

from shield.cli.serve import _resolve_allowed_tools, _resolve_server_cors_origins
from shield.core.config import ShieldConfig


@pytest.mark.parametrize(
    "configured",
    [
        "code_interpreter,file_read",
        ["code_interpreter", "file_read"],
    ],
)
def test_tools_enabled_is_used_by_serve(configured):
    config = ShieldConfig()
    config.tools.enabled = configured

    allowed, explicit = _resolve_allowed_tools(config)

    assert allowed == {"code_interpreter", "file_read"}
    assert explicit is True


def test_tools_enabled_takes_precedence_over_legacy_agent_tools():
    config = ShieldConfig()
    config.tools.enabled = "file_read"
    config.agent.tools = "calculator"

    allowed, explicit = _resolve_allowed_tools(config)

    assert allowed == {"file_read"}
    assert explicit is True


def test_agent_tools_remains_a_backward_compatible_fallback():
    config = ShieldConfig()
    config.agent.tools = "file_read"

    allowed, explicit = _resolve_allowed_tools(config)

    assert allowed == {"file_read"}
    assert explicit is True


def test_serve_defaults_tools_when_no_selection_is_configured():
    allowed, explicit = _resolve_allowed_tools(ShieldConfig())

    # Read-only personal-data tools plus reasoning; no web search by default.
    assert allowed == {
        "think",
        "calculator",
        "get_calendar_events",
        "search_calendar",
        "get_upcoming_special_dates",
        "search_email",
        "read_latest_email",
        "get_email",
        "get_email_thread",
        # Phase 5: proposal only; execution needs the user's approval.
        "propose_email",
        "propose_calendar_event",
        "propose_event_change",
        "propose_reminder",
        "remember",
        "recall_memory",
        "forget_memory",
        "take_note",
        "search_notes",
    }
    assert "web_search" not in allowed
    assert explicit is False


def test_cors_environment_overrides_configured_defaults(monkeypatch):
    monkeypatch.setenv(
        "SHIELD_CORS_ORIGINS",
        " https://frontend.example, https://admin.example ",
    )

    origins = _resolve_server_cors_origins(["http://localhost:5173"])

    assert origins == ["https://frontend.example", "https://admin.example"]


def test_cors_config_is_used_without_environment(monkeypatch):
    monkeypatch.delenv("SHIELD_CORS_ORIGINS", raising=False)

    origins = _resolve_server_cors_origins(["http://localhost:5173"])

    assert origins == ["http://localhost:5173"]
