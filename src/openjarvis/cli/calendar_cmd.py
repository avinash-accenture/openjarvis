"""``jarvis calendar doctor``: check local Calendar access."""

from __future__ import annotations

from datetime import datetime, time, timedelta

import click


@click.group("calendar")
def calendar() -> None:
    """Local Calendar access."""


@calendar.command("doctor")
@click.option("--days", default=7, show_default=True)
def doctor(days: int) -> None:
    """Request Calendar permission if needed and list upcoming events."""
    from openjarvis.connectors import apple_calendar_eventkit as ek
    from openjarvis.connectors.apple_calendar import AppleCalendarConnector

    connector = AppleCalendarConnector(days_ahead=days)
    using = "EventKit" if connector._uses_eventkit() else "Calendar Cache (SQLite)"
    click.echo(f"macOS:   {ek.macos_major() or 'not macOS'}")
    click.echo(f"Backend: {using}")
    if connector._uses_eventkit():
        click.echo(f"Status:  {ek.describe()}")
        if ek.available() and ek.authorization_status() == "not determined":
            click.echo("Requesting Calendar access (approve the macOS prompt)...")
            click.echo("Granted." if ek.request_access() else "Not granted.")
    elif not connector.is_connected():
        click.echo("The Calendar Cache database was not found.")
        raise SystemExit(1)
    try:
        events = list(connector.sync())
    except PermissionError as exc:
        click.echo(str(exc))
        raise SystemExit(1)
    click.echo(f"\n{len(events)} event(s) from today through the next {days} days:")
    for doc in events[:20]:
        meta = doc.metadata
        click.echo(
            f"  {meta.get('start', '')[:16]:<16}  {doc.title}  [{meta.get('calendar', '')}]"
        )
