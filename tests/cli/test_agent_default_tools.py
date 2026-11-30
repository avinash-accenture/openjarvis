"""`shield ask/chat -a personal` gets the read-only mail and calendar tools."""

from __future__ import annotations

from shield.cli._tool_names import agent_default_tools, resolve_tool_names


def test_personal_agent_defaults_to_read_only_personal_tools() -> None:
    from shield.cli.serve import _DEFAULT_TOOLS
    from shield.security.tool_policy import DEFAULT_ALLOWED_TOOLS

    names = agent_default_tools("personal")
    assert "get_calendar_events" in names and "read_latest_email" in names
    # The same read-only set the server uses, all on the allowlist.
    assert set(names) <= set(_DEFAULT_TOOLS) <= set(DEFAULT_ALLOWED_TOOLS)
    assert not any(v in n for n in names for v in ("send", "delete", "exec"))


def test_other_agents_and_explicit_choices_are_unchanged() -> None:
    assert agent_default_tools("simple") == []
    assert agent_default_tools(None) == []
    # --tools and config still win over the default.
    assert resolve_tool_names("think", None, agent_default_tools("personal")) == [
        "think"
    ]
    assert resolve_tool_names(
        None, ["calculator"], agent_default_tools("personal")
    ) == ["calculator"]
    assert "search_email" in resolve_tool_names(
        None, None, None, agent_default_tools("personal")
    )
