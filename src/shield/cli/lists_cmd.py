# ruff: noqa: E501
"""``shield lists``: the shared shopping lists from the command line."""

from __future__ import annotations

import click
from rich.console import Console
from rich.markup import escape


def _store():
    from shield.lists import get_store

    return get_store()


@click.group("lists", invoke_without_command=True)
@click.pass_context
def lists(ctx) -> None:
    """Shopping lists (one per shop), shared live with the app and your phone."""
    if ctx.invoked_subcommand is None:
        ctx.invoke(show_cmd, name=())


@lists.command("show")
@click.argument("name", nargs=-1)
@click.option("--all", "show_done", is_flag=True, help="Include ticked-off items.")
def show_cmd(name, show_done: bool = False) -> None:
    """What's on a list (or on all of them): shield lists show costco"""
    from shield.lists import names

    console = Console()
    store = _store()
    wanted = None
    if name:
        wanted = names.resolve(" ".join(name), store.list_names())
        if wanted is None:
            raise click.ClickException(f"There is no {' '.join(name)} list.")
    for entry in store.lists():
        if wanted and entry["name"] != wanted:
            continue
        items = store.items(entry["name"], include_done=show_done)
        if not items and not wanted:
            continue
        console.print(f"[bold]{escape(entry['name'])}[/bold]")
        if not items:
            console.print("  (empty)")
        for item in items:
            box = "[green]✓[/green]" if item.done else "☐"
            who = f"  [dim]{escape(item.added_by)}[/dim]" if item.added_by not in ("", "you") else ""
            console.print(f"  {box} {escape(item.text)}  [dim]#{item.id}[/dim]{who}")


@lists.command("add")
@click.argument("name")
@click.argument("items", nargs=-1, required=True)
def add_cmd(name: str, items) -> None:
    """Add items: shield lists add costco "milk, eggs" bananas"""
    from shield.lists import names
    from shield.lists.commands import split_items
    from shield.lists.store import ListRefused

    store = _store()
    target = names.resolve(name, store.list_names())
    if target == "":
        target = names.settings().default_list or "Groceries"
    target = target or names.display(name)
    texts = [part for item in items for part in split_items(item)]
    try:
        added, already = store.add(target, texts, "you")
    except ListRefused as exc:
        raise click.ClickException(str(exc)) from exc
    console = Console()
    if added:
        console.print(f"Added to {escape(target)}: {escape(', '.join(i.text for i in added))}")
    if already:
        console.print(f"Already there: {escape(', '.join(i.text for i in already))}")


@lists.command("done")
@click.argument("items", nargs=-1, required=True)
def done_cmd(items) -> None:
    """Tick items off (by name or #id): shield lists done milk "#12" """
    from shield.lists.store import ListRefused

    store = _store()
    console = Console()
    names_wanted = []
    for item in items:
        if item.lstrip("#").isdigit():
            try:
                ticked = store.set_done(int(item.lstrip("#")), True, "you")
                console.print(f"Ticked off {escape(ticked.text)}")
            except ListRefused as exc:
                raise click.ClickException(str(exc)) from exc
        else:
            names_wanted.append(item)
    if names_wanted:
        ticked, missing = store.tick_matching(names_wanted, None, "you")
        for item in ticked:
            console.print(f"Ticked off {escape(item.text)} ({escape(item.list)})")
        for name in missing:
            console.print(f"[yellow]Not on a list: {escape(name)}[/yellow]")


@lists.command("clear")
@click.argument("name", nargs=-1)
@click.option("--everything", is_flag=True, help="Also remove items not ticked off.")
def clear_cmd(name, everything: bool) -> None:
    """Remove ticked-off items from a list (or from all)."""
    from shield.lists import names

    store = _store()
    target = None
    if name:
        target = names.resolve(" ".join(name), store.list_names())
        if target is None:
            raise click.ClickException(f"There is no {' '.join(name)} list.")
    count = store.clear(target or None, "you", done_only=not everything)
    Console().print(f"Removed {count} item(s).")


@lists.command("say")
@click.argument("text", nargs=-1, required=True)
def say_cmd(text) -> None:
    """Try a sentence as Sam hears it: shield lists say what do I need from costco"""
    from shield.lists.commands import handle

    reply = handle(" ".join(text))
    Console().print(escape(reply.text) if reply else "That isn't a list command.")


@lists.command("key")
@click.option("--new", "make_new", is_flag=True, help="Make a new key (the old one stops working).")
@click.option("--remove", is_flag=True, help="Turn the lists key off.")
def key_cmd(make_new: bool, remove: bool) -> None:
    """The lists key: lets family use the shared lists (and nothing else)."""
    from shield.lists import access

    console = Console()
    if remove:
        console.print("Lists key removed." if access.remove_lists_key() else "There was no lists key.")
        return
    key = access.lists_key()
    if make_new or not key:
        key = access.new_lists_key()
        console.print("New lists key made.")
    console.print(f"[bold]{key}[/bold]")
    console.print(
        "It opens only /api/lists and /api/quick. Paste it in SHIELD > Settings > API key "
        "on their phone, or use it in the Shortcut. Your mail, calendar, notes and chat stay closed."
    )
