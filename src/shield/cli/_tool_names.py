"""Helpers for resolving CLI tool selections."""

from __future__ import annotations

from typing import Any


def _normalize_tool_names(value: Any) -> list[str]:
    """Normalize configured tool names from string or list-like values."""
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, (list, tuple, set)):
        names = []
        for item in value:
            text = str(item).strip()
            if text:
                names.append(text)
        return names

    text = str(value).strip()
    return [text] if text else []


def resolve_tool_names(
    cli_value: str | None,
    *configured_values: Any,
) -> list[str]:
    """Resolve tool names, preferring explicit CLI values over config fallbacks."""
    cli_names = _normalize_tool_names(cli_value)
    if cli_names:
        return cli_names

    for configured in configured_values:
        names = _normalize_tool_names(configured)
        if names:
            return names

    return []


def agent_default_tools(agent_name: str | None) -> list[str]:
    """Tools an agent gets when neither the command line nor config names any.

    The personal agent gets the same read-only mail and calendar tools as
    the server, so `shield ask -a personal` and `shield chat -a personal`
    answer from your data like the web app does.
    """
    if agent_name != "personal":
        return []
    from shield.tools.action_tools import ACTION_TOOLS
    from shield.tools.memory_tools import MEMORY_TOOLS
    from shield.tools.note_tools import NOTE_TOOLS
    from shield.tools.personal_data import PERSONAL_DATA_TOOLS

    return ["think", "calculator", *PERSONAL_DATA_TOOLS, *ACTION_TOOLS, *MEMORY_TOOLS, *NOTE_TOOLS]
