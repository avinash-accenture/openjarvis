# ruff: noqa: E501
"""The assistant's notes tools: take a note, search notes."""

from __future__ import annotations

import re
from typing import Any

from shield.actions import context
from shield.core.registry import ToolRegistry
from shield.core.types import ToolResult
from shield.tools._stubs import BaseTool, ToolSpec

NOTE_TOOLS = ("take_note", "search_notes")

#: The user's own message asks to write something down.
NOTE_REQUEST = re.compile(
    r"\b(take a note|make a note|add a note|note down|jot|write (?:this |that |it )?down|note:|"
    r"save (?:this|that) as a note)\b",
    re.IGNORECASE,
)


def describe(note: Any) -> str:
    return f"[{note.ref}] {note.text} ({(note.created_at or '')[:10]})"


@ToolRegistry.register("take_note")
class TakeNoteTool(BaseTool):
    tool_id = "take_note"
    is_local = True

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description=(
                "Save a note for the user, in their words. Only when their latest "
                "message asks you to note, jot or write something down."
            ),
            parameters={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
            category="notes",
        )

    def execute(self, **params: Any) -> ToolResult:
        from shield.notes import NoteRefused, get_store

        turn = context.current_turn()
        if not (turn and NOTE_REQUEST.search(turn.question or "")):
            return ToolResult(
                tool_name=self.tool_id,
                content="Only take a note when the user asks you to write something down.",
                success=False,
            )
        try:
            note = get_store().add(
                str(params.get("text") or ""),
                source="you",
                provenance={"question": (turn.question or "")[:500], "channel": turn.channel},
            )
        except NoteRefused as exc:
            return ToolResult(tool_name=self.tool_id, content=str(exc), success=False)
        return ToolResult(
            tool_name=self.tool_id,
            content=f"Noted {describe(note)}.",
            metadata={"note_id": note.id},
        )


@ToolRegistry.register("search_notes")
class SearchNotesTool(BaseTool):
    tool_id = "search_notes"
    is_local = True

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self.tool_id,
            description="Search the user's notes. Cite results as [n12].",
            parameters={
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
            category="notes",
        )

    def execute(self, **params: Any) -> ToolResult:
        from shield.notes import get_store

        found = get_store().search(str(params.get("query") or ""), limit=8)
        if not found:
            return ToolResult(tool_name=self.tool_id, content="No notes match.")
        return ToolResult(tool_name=self.tool_id, content="\n".join(describe(n) for n in found))
