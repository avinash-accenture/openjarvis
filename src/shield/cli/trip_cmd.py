# ruff: noqa: E501
"""``shield trip``: trips you've booked, read from airline confirmation emails."""

from __future__ import annotations

from datetime import date
from typing import Tuple

import click


@click.group(invoke_without_command=True)
@click.pass_context
def trip(ctx: click.Context) -> None:
    """Booked trips: flights, confirmation codes, reminders."""
    if ctx.invoked_subcommand:
        return
    from shield.planning import trips

    store = trips.TripStore()
    found = trips.upcoming(store)
    if not found:
        click.echo("No upcoming trips. SHIELD reads airline confirmation emails every 6 hours; read them now: shield trip scan")
        return
    home, drive = trips._home_airports(), store.drive_minutes()
    for t in found:
        click.echo(f"[{t.id}]")
        for line in trips.lines(t, home, drive):
            click.echo(line)
        for f in trips.forecast(t, date.today()):
            click.echo(f"  Forecast {f}")


@trip.command("scan")
@click.option("--days", default=120, show_default=True, help="How far back to read mail.")
def scan_cmd(days: int) -> None:
    """Read airline confirmation emails now (on this Mac; nothing is sent)."""
    from shield.planning import trips

    found = trips.scan(days=days)
    if not found:
        click.echo("No new or changed trips in the airline emails.")
    for result, t in found:
        flights = f"{len(t.segments)} flight{'s' * (len(t.segments) != 1)}" if t.segments else "flights not readable"
        click.echo(f"{result.capitalize()}: {t.airline} {t.code or ''} ({flights}). See: shield trip")


@trip.command("add")
@click.option("--code", default="", help="Confirmation code.")
@click.option("--airline", default="", help="Airline name.")
@click.option("--flight", "flights", multiple=True, required=True,
              help='"B6 1203 EWR MCO 2027-04-10 08:15 11:00" (number, from, to, date, departs, lands); repeat for each flight.')
def add_cmd(code: str, airline: str, flights: Tuple[str, ...]) -> None:
    """Add a trip by hand (when the email couldn't be read)."""
    from shield.planning import trips

    parsed = []
    for f in flights:
        parts = f.split()
        if len(parts) not in (6, 7):
            raise click.ClickException(f'Expected "B6 1203 EWR MCO 2027-04-10 08:15 11:00", got "{f}".')
        parsed.append({"number": f"{parts[0]} {parts[1]}", "origin": parts[2], "dest": parts[3], "date": parts[4],
                       "depart": parts[5], "arrive": parts[6] if len(parts) == 7 else ""})
    try:
        t = trips.manual(code, airline, parsed)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    store = trips.TripStore()
    store.save(t)
    trips._link_all(store, date.today())
    click.echo(f"Saved [{t.id}]. See: shield trip")


@trip.command("remove")
@click.argument("trip_id")
def remove_cmd(trip_id: str) -> None:
    """Remove a trip (a later scan won't bring it back)."""
    from shield.planning import trips

    if not trips.TripStore().hide(trip_id):
        raise click.ClickException(f"No trip {trip_id}. See: shield trip")
    click.echo("Removed.")


@trip.command("calendar")
@click.argument("trip_id")
def calendar_cmd(trip_id: str) -> None:
    """Prepare a calendar entry for each flight (each waits for your approval)."""
    from shield.planning import trips

    t = trips.TripStore().get(trip_id)
    if t is None or not t.segments:
        raise click.ClickException(f"No flights for {trip_id}. See: shield trip")
    try:
        ids = trips.propose_calendar(t)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"{len(ids)} calendar entr{'ies' if len(ids) != 1 else 'y'} waiting for approval: shield actions (or Actions in the app).")


@trip.command("drive")
@click.argument("minutes", type=click.IntRange(5, 300))
def drive_cmd(minutes: int) -> None:
    """Minutes to drive to your airport (for the leave-by reminder; default 45)."""
    from shield.planning import trips

    trips.TripStore().set_meta("drive_minutes", str(minutes))
    click.echo(f"Drive to the airport: {minutes} minutes.")
