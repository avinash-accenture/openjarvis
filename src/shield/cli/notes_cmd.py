# ruff: noqa: E501
"""``shield notes``: your notes from the command line."""

from __future__ import annotations

import click
from rich.console import Console
from rich.markup import escape


def _store():
    from shield.notes import get_store

    return get_store()


def _print(note) -> None:
    Console().print(f"[bold]{note.ref}[/bold]  {escape(note.text)}  [dim]{note.created_at[:10]}[/dim]")


@click.group("notes")
def notes() -> None:
    """Take, search and delete notes."""


@notes.command("add")
@click.argument("text", nargs=-1, required=True)
def add_cmd(text) -> None:
    """Write a note."""
    from shield.notes import NoteRefused

    try:
        _print(_store().add(" ".join(text), source="you", provenance={"channel": "cli"}))
    except NoteRefused as exc:
        raise click.ClickException(str(exc)) from exc


@notes.command("list")
def list_cmd() -> None:
    """Latest notes first."""
    items = _store().list(limit=50)
    if not items:
        click.echo("No notes yet.")
    for note in items:
        _print(note)


@notes.command("search")
@click.argument("query", nargs=-1, required=True)
def search_cmd(query) -> None:
    """Find notes by words."""
    items = _store().search(" ".join(query), limit=20)
    if not items:
        click.echo("No notes match.")
    for note in items:
        _print(note)


@notes.command("delete")
@click.argument("note_id")
def delete_cmd(note_id: str) -> None:
    """Delete a note by its id, like n3."""
    from shield.notes import NoteRefused

    try:
        note = _store().delete(note_id)
    except NoteRefused as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Deleted: {note.text}")
