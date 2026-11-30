"""``shield memories``: see and control what SHIELD remembers."""

from __future__ import annotations

import json
import sys

import click
from rich.console import Console
from rich.markup import escape


def _store():
    from shield.personal_memory import get_store

    return get_store()


def _line(memory) -> str:
    marks = []
    if memory.status != "active":
        marks.append("[yellow]suggested[/yellow]")
    if memory.pinned:
        marks.append("pinned")
    if memory.sensitive:
        marks.append("sensitive")
    extra = f" ({', '.join(marks)})" if marks else ""
    when = (memory.updated_at or memory.created_at)[:10]
    return (
        f"[bold]{memory.ref}[/bold]  {escape(memory.text)}  "
        f"[dim]{memory.category} · {memory.source} · {when}[/dim]{extra}"
    )


@click.group("memories")
def memories() -> None:
    """See, add, change and delete what SHIELD remembers about you."""


@memories.command("list")
@click.option("--suggested", is_flag=True, help="Only suggestions waiting for you.")
def list_cmd(suggested: bool) -> None:
    """Everything remembered (or only suggestions)."""
    console = Console()
    items = _store().list("suggested" if suggested else None)
    if not items:
        console.print("Nothing remembered yet.")
    for memory in items:
        console.print(_line(memory))


@memories.command("search")
@click.argument("query", nargs=-1, required=True)
def search_cmd(query) -> None:
    """Find memories by words."""
    console = Console()
    items = _store().search(" ".join(query), limit=20, include_suggested=True)
    if not items:
        console.print("Nothing matches.")
    for memory in items:
        console.print(_line(memory))


@memories.command("add")
@click.argument("text", nargs=-1, required=True)
@click.option("--category", default="", help="preference, person, project, ...")
def add_cmd(text, category: str) -> None:
    """Remember something (trusted, since it comes from you)."""
    from shield.personal_memory import MemoryRefused

    try:
        memory = _store().add(
            " ".join(text),
            source="you",
            trusted=True,
            category=category,
            provenance={"channel": "cli"},
        )
    except MemoryRefused as exc:
        raise click.ClickException(str(exc)) from exc
    Console().print(_line(memory))


@memories.command("edit")
@click.argument("memory_id")
@click.argument("text", nargs=-1, required=True)
def edit_cmd(memory_id: str, text) -> None:
    """Change a memory's wording; the old wording is kept as history."""
    from shield.personal_memory import MemoryRefused
    from shield.personal_memory.store import _parse_id

    try:
        memory = _store().update(
            _parse_id(memory_id) or -1, " ".join(text), source="you"
        )
    except MemoryRefused as exc:
        raise click.ClickException(str(exc)) from exc
    Console().print(_line(memory))


@memories.command("accept")
@click.argument("memory_id")
def accept_cmd(memory_id: str) -> None:
    """Accept a suggestion so SHIELD uses it."""
    from shield.personal_memory import MemoryRefused
    from shield.personal_memory.store import _parse_id

    try:
        memory = _store().accept(_parse_id(memory_id) or -1)
    except MemoryRefused as exc:
        raise click.ClickException(str(exc)) from exc
    Console().print(_line(memory))


@memories.command("pin")
@click.argument("memory_id")
@click.option("--off", is_flag=True, help="Unpin.")
def pin_cmd(memory_id: str, off: bool) -> None:
    """Use a memory in every conversation (or --off)."""
    from shield.personal_memory import MemoryRefused
    from shield.personal_memory.store import _parse_id

    try:
        memory = _store().set_pinned(_parse_id(memory_id) or -1, not off)
    except MemoryRefused as exc:
        raise click.ClickException(str(exc)) from exc
    Console().print(_line(memory))


@memories.command("forget")
@click.argument("memory_id")
def forget_cmd(memory_id: str) -> None:
    """Delete a memory for good."""
    from shield.personal_memory import MemoryRefused
    from shield.personal_memory.store import _parse_id

    store = _store()
    memory = store.get(memory_id)
    if memory is None:
        raise click.ClickException("No such memory.")
    try:
        store.delete(_parse_id(memory_id) or -1)
    except MemoryRefused as exc:
        raise click.ClickException(str(exc)) from exc
    Console().print(f"Forgotten: {escape(memory.text)}")


@memories.command("export")
def export_cmd() -> None:
    """Everything remembered, as JSON (to back up or inspect)."""
    items = [m.to_dict() for m in _store().list()]
    click.echo(json.dumps({"memories": items}, indent=2, ensure_ascii=False))


@memories.command("clear")
@click.option("--yes", is_flag=True)
def clear_cmd(yes: bool) -> None:
    """Delete every memory."""
    if not yes:
        if not sys.stdin.isatty() or not click.confirm(
            "Delete everything SHIELD remembers?"
        ):
            raise click.ClickException("Not deleted.")
    count = _store().clear()
    Console().print(f"Deleted {count} memories.")
