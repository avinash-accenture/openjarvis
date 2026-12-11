# ruff: noqa: E501
"""``shield actions``: review, approve and cancel proposed actions."""

from __future__ import annotations

import json
import sys

import click
from rich.console import Console
from rich.markup import escape

_STATUS_STYLE = {
    "pending": "yellow",
    "executing": "cyan",
    "done": "green",
    "failed": "red",
    "unknown": "magenta",
    "cancelled": "dim",
    "expired": "dim",
}


def _store():
    from shield.actions.store import get_store

    return get_store()


def _print_action(console: Console, action, full: bool = False) -> None:
    style = _STATUS_STYLE.get(action.status, "white")
    console.print(
        f"[bold]{action.id}[/bold]  [{style}]{action.status}[/{style}]  "
        f"{escape(action.label)}: {escape(action.summary)}"
    )
    if not full:
        return
    payload = action.payload
    if action.kind.startswith("email"):
        console.print(f"  To:      {escape(', '.join(payload.get('to', [])))}")
        if payload.get("cc"):
            console.print(f"  Cc:      {escape(', '.join(payload['cc']))}")
        console.print(f"  Subject: {escape(payload.get('subject', ''))}")
        console.print("  Body:")
        for line in str(payload.get("body", "")).splitlines() or [""]:
            console.print(f"    {escape(line)}")
    elif action.kind == "calendar_update":
        for key, value in payload.get("changes", {}).items():
            before = payload.get("before", {}).get(key, "")
            console.print(f"  {key}: {escape(str(before))} -> {escape(str(value))}")
    else:
        for key, value in payload.items():
            if value not in ("", None, False):
                console.print(f"  {key}: {escape(str(value))}")
    for warning in action.warnings:
        console.print(f"  [yellow]! {escape(warning)}[/yellow]")
    question = action.provenance.get("question")
    if question:
        console.print(f"  Asked: [dim]{escape(question)}[/dim]")
    if action.result:
        console.print(f"  Result: {escape(action.result)}")
    if action.error:
        console.print(f"  [red]Error: {escape(action.error)}[/red]")
    console.print(f"  Expires: {action.expires_at}")


@click.group("actions")
def actions() -> None:
    """Review, approve and cancel actions SHIELD has proposed."""


@actions.command("list")
@click.option("--all", "show_all", is_flag=True, help="Include finished ones.")
def list_cmd(show_all: bool) -> None:
    """Actions waiting for you (or all recent ones)."""
    from datetime import datetime, timedelta, timezone

    console = Console()
    items = _store().list(None if show_all else ["pending", "failed"])
    lapsed = []
    if not show_all:
        # Recently expired ones explain "where is my event?": it was prepared
        # but never approved, so nothing was added.
        since = datetime.now(timezone.utc) - timedelta(days=3)
        for action in _store().list(["expired"]):
            try:
                expired_at = datetime.fromisoformat(action.expires_at)
            except ValueError:
                continue
            if expired_at >= since:
                lapsed.append(action)
    if not items and not lapsed:
        console.print("Nothing waiting for approval.")
        return
    for action in items:
        _print_action(console, action)
    if lapsed:
        console.print(
            "\n[yellow]Expired without approval (nothing was done). "
            "Ask again to prepare a fresh one:[/yellow]"
        )
        for action in lapsed:
            _print_action(console, action)


@actions.command("show")
@click.argument("action_id")
def show_cmd(action_id: str) -> None:
    """Everything about one action."""
    action = _store().get(action_id)
    if action is None:
        raise click.ClickException("No such action.")
    _print_action(Console(), action, full=True)


@actions.command("approve")
@click.argument("action_id")
@click.option("--yes", is_flag=True, help="Don't ask again (scripts).")
def approve_cmd(action_id: str, yes: bool) -> None:
    """Show an action, ask, then carry it out once."""
    from shield.actions.execute import execute
    from shield.actions.store import ActionError

    console = Console()
    action = _store().get(action_id)
    if action is None:
        raise click.ClickException("No such action.")
    _print_action(console, action, full=True)
    if action.status not in ("pending", "failed"):
        raise click.ClickException(f"This action is {action.status}.")
    if not yes:
        if not sys.stdin.isatty():
            raise click.ClickException("Approve interactively, or pass --yes.")
        if not click.confirm(f"\nApprove and carry out {action.id}?", default=False):
            console.print("Not approved.")
            return
    try:
        done = _store().approve(action.id, action.payload_hash, execute, "user:cli")
    except ActionError as exc:
        raise click.ClickException(str(exc)) from exc
    _print_action(console, done)
    if done.result:
        console.print(escape(done.result))
    if done.error:
        console.print(f"[red]{escape(done.error)}[/red]")


@actions.command("cancel")
@click.argument("action_id")
def cancel_cmd(action_id: str) -> None:
    """Cancel an action so it can never run."""
    from shield.actions.store import ActionError

    try:
        action = _store().cancel(action_id, actor="user:cli")
    except ActionError as exc:
        raise click.ClickException(str(exc)) from exc
    _print_action(Console(), action)


@actions.command("log")
@click.option("--verify", is_flag=True, help="Check the log has not been altered.")
@click.option("-n", "limit", default=30, show_default=True)
def log_cmd(verify: bool, limit: int) -> None:
    """The local audit log of every proposal and decision."""
    from shield.actions import audit

    console = Console()
    if verify:
        ok, message = audit.verify()
        console.print(f"[{'green' if ok else 'red'}]{escape(message)}[/]")
        if not ok:
            raise SystemExit(1)
        return
    for entry in audit.read(limit=limit):
        details = json.dumps(entry.get("details", {}), ensure_ascii=False)
        console.print(
            f"{entry.get('ts', '')}  {entry.get('action', '')}  "
            f"[bold]{escape(str(entry.get('event', '')))}[/bold]  "
            f"{escape(str(entry.get('actor', '')))}  [dim]{escape(details[:160])}[/dim]"
        )


@actions.command("doctor")
def doctor_cmd() -> None:
    """Check permissions for Mail, Calendar and Reminders actions."""
    from shield.core.config import load_config

    console = Console()
    config = load_config()
    settings = config.actions
    from shield.cli._tool_names import resolve_tool_names

    configured = resolve_tool_names(None, config.tools.enabled, config.agent.tools)
    if configured:
        from shield.tools.action_tools import ACTION_TOOLS
        from shield.tools.personal_data import PERSONAL_DATA_TOOLS

        missing = [n for n in (*PERSONAL_DATA_TOOLS, *ACTION_TOOLS) if n not in configured]
        if missing:
            console.print(
                "[red]Your config's \\[tools] enabled list leaves out "
                f"{len(missing)} of the assistant's mail, calendar and action "
                "tools, so it can't read your data or propose actions.[/red] "
                "Remove that line from ~/.shield/config.toml (SHIELD then uses "
                "its safe default set), then run: shield remote install-server"
            )
    console.print(
        f"Actions: {'on' if settings.enabled else 'off'} "
        f"(drafts {settings.email_drafts}, send {settings.email_send}, "
        f"calendar {settings.calendar}, reminders {settings.reminders}; "
        f"proposals expire after {settings.expire_hours:g} h)"
    )
    if sys.platform != "darwin":
        console.print("[yellow]Mail, Calendar and Reminders need macOS.[/yellow]")
        return
    from shield.connectors import apple_calendar_eventkit as ek

    if not ek.available():
        console.print("[red]EventKit is not available (pyobjc-framework-EventKit).[/red]")
    else:
        kit = ek._eventkit()
        names = {0: "not asked yet", 1: "restricted", 2: "denied", 3: "granted", 4: "write-only"}
        for label, entity in (("Calendar", 0), ("Reminders", 1)):
            status = int(kit.EKEventStore.authorizationStatusForEntityType_(entity))
            console.print(f"{label}: {names.get(status, status)}")
        console.print(
            "[dim]Reminders is asked for the first time you approve a reminder.[/dim]"
        )
    console.print(
        "Mail: permission to control Mail is asked the first time you approve an "
        "email. Check System Settings > Privacy & Security > Automation."
    )
