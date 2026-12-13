"""``shield calendar doctor``: check local Calendar access."""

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
    from shield.connectors import apple_calendar_eventkit as ek
    from shield.connectors.apple_calendar import AppleCalendarConnector

    connector = AppleCalendarConnector(days_ahead=days)
    using = "EventKit" if connector._uses_eventkit() else "Calendar Cache (SQLite)"
    click.echo(f"macOS:   {ek.macos_major() or 'not macOS'}")
    click.echo(f"Backend: {using}")
    if connector._uses_eventkit():
        click.echo(f"Status:  {ek.describe()}")
        if ek.available() and ek.authorization_status() == "not determined":
            click.echo("Requesting Calendar access (approve the macOS prompt)...")
            click.echo("Granted." if ek.request_access() else "Not granted.")
        if ek.available() and ek.authorization_status() == "granted":
            try:
                _show_calendars()
            except Exception as exc:  # noqa: BLE001
                click.echo(f"(Could not list calendars: {exc})")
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


def _show_calendars() -> None:
    """Writable calendars, and which one approved new events go into."""
    from shield.actions.calendar_exec import (
        _configured_calendar,
        describe_calendar,
    )
    from shield.connectors import apple_calendar_eventkit as ek

    kit = ek._eventkit()
    store = kit.EKEventStore.alloc().init()
    default = store.defaultCalendarForNewEvents()
    configured = _configured_calendar()
    rows = []
    for calendar in store.calendarsForEntityType_(0) or []:
        try:
            if not calendar.allowsContentModifications():
                continue
        except Exception:  # noqa: BLE001
            pass
        rows.append(describe_calendar(calendar))
    target = configured or (describe_calendar(default)["title"] if default else "")
    click.echo(f"\nNew events go to: {target or '(none set)'}"
               + (" [calendar.default_calendar]" if configured else " [macOS default]"))
    click.echo("Calendars SHIELD can add to:")
    for row in sorted(rows, key=lambda r: (r["account"], r["title"])):
        flag = "  <- only on this Mac, not on your phone" if row["mac_only"] else ""
        click.echo(f"  {row['title']:<24} {row['account']}{flag}")
    if any(r["title"] == target and r["mac_only"] for r in rows):
        click.echo(
            "\nEvents land in a Mac-only calendar. Choose a synced one:\n"
            "  shield config set calendar.default_calendar <name>"
        )
