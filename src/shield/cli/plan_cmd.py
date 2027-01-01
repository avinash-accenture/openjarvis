# ruff: noqa: E501
"""``shield plan``: school breaks, your travel wishlist, flight-price watches."""

from __future__ import annotations

from datetime import date
from typing import Optional, Tuple

import click


def _edit_about(change) -> None:  # noqa: ANN001
    from shield.ontology import aboutfile

    text = aboutfile.read()
    try:
        new = change(text)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    aboutfile.write(new)
    try:
        from shield.ontology.importer import import_file

        result = import_file()
        if result.errors:
            click.echo("Saved, but about-me has problems: " + "; ".join(result.errors[:3]), err=True)
    except Exception:  # noqa: BLE001 - the running server picks the save up anyway
        pass


@click.group(invoke_without_command=True)
@click.pass_context
def plan(ctx: click.Context) -> None:
    """Upcoming school breaks, trip ideas from your wishlist, and when to book."""
    if ctx.invoked_subcommand is None:
        from shield.planning.plans import build, lines

        data = build()
        t = data["travellers"]
        click.echo(f"Flying from {', '.join(data['airports']) or '(no home airport: shield plan airports EWR)'}"
                   f"; airlines: {', '.join(data['airlines']) or 'any'}; travellers: {t.text()}.")
        if not data["key"]:
            click.echo("Flight prices: off (no key). Add one with: shield plan key")
        else:
            click.echo(f"Flight prices: on; {data['used']} of {data['budget']} searches used this month.")
        click.echo("")
        for line in lines(data):
            click.echo(line)


@plan.command("breaks")
def breaks_cmd() -> None:
    """School breaks of 3 days or more, from the school calendar."""
    from shield.ontology.store import get_store
    from shield.planning import breaks

    store = get_store()
    found = breaks.find(store, wishlist=[])  # school breaks only
    if not breaks.school_children(store):
        schools = store.entities("school")
        if not schools:
            raise click.ClickException('No [[school]] in about-me: add one with relation = "<child> attends this" and calendar = "<its name in the Calendar app>".')
        lines = []
        for school in schools:
            calendars = [f.value for f in store.facts(school, "calendar")]
            pupils = [p.name for p in store.entities("person") if any(s.id == school.id for s in store.related(p, "attends"))]
            who = ', '.join(pupils) or '(nobody: add relation = "<child> attends this")'
            lines.append(f"{school.name}: calendar = {', '.join(calendars) or '(none)'}; attended by {who}")
        raise click.ClickException("No school with both a calendar and a child who attends it.\n  " + "\n  ".join(lines))
    for b in found:
        click.echo(f"{b.text()} [{b.kind}]")
    if not found:
        click.echo("No breaks of 3 days or more in the next 13 months.")


@plan.command("airports")
@click.argument("codes", nargs=-1)
def airports_cmd(codes: Tuple[str, ...]) -> None:
    """Your home airports, preferred first: shield plan airports EWR JFK (none: clear)."""
    import re

    from shield.planning.prefs import set_me_key

    values = [c.strip().upper() for c in codes]
    bad = [c for c in values if not re.match(r"^[A-Z]{3}$", c)]
    if bad:
        raise click.ClickException(f"Use 3-letter airport codes (like EWR): {', '.join(bad)}")
    _edit_about(lambda text: set_me_key(text, "home_airport", values))
    click.echo(f"Home airports: {', '.join(values) or 'cleared'} (saved in about-me).")


@plan.command("airlines")
@click.argument("names", nargs=-1)
def airlines_cmd(names: Tuple[str, ...]) -> None:
    """Airlines you prefer: shield plan airlines United JetBlue (none: clear)."""
    from shield.planning.prefs import set_me_key

    values = [n.strip() for n in names if n.strip()]
    _edit_about(lambda text: set_me_key(text, "preferred_airline", values))
    click.echo(f"Preferred airlines: {', '.join(values) or 'cleared'} (saved in about-me).")


@plan.group("wish", invoke_without_command=True)
@click.pass_context
def wish(ctx: click.Context) -> None:
    """Your travel wishlist (shown when run alone)."""
    if ctx.invoked_subcommand is None:
        from shield.planning.prefs import wishes

        items = wishes()
        if not items:
            click.echo('Your wishlist is empty: shield plan wish add "Orlando" --airport MCO --days 4-7 --season spring')
        for w in items:
            where = f"fly to {'/'.join(w.airports)}" if w.flies else "drive"
            seasons = ", ".join(w.seasons) or "any break"
            length = f"{w.min_days}" if w.min_days == w.max_days else f"{w.min_days}-{w.max_days}"
            click.echo(f"{w.place}: {length} days, {where}, {seasons}"
                       + (f", {w.country}" if w.abroad else "") + (f". {w.notes}" if w.notes else ""))


@wish.command("add")
@click.argument("place")
@click.option("--airport", multiple=True, help="Airport code(s) there, e.g. MCO. Leave out for a drive.")
@click.option("--days", default="", help='Trip length that suits it: "4-7" or "5".')
@click.option("--season", multiple=True, help="thanksgiving, winter, february, spring, summer, long weekend, any.")
@click.option("--country", default="", help="Leave out for the US.")
@click.option("--dates", default="", help='Your own dates, not a school break: "2027-03-12 to 2027-03-16".')
@click.option("--flex", default=0, type=int, help="With --dates: days either side worth checking (0-7).")
@click.option("--notes", default="")
def wish_add(place: str, airport: Tuple[str, ...], days: str, season: Tuple[str, ...], country: str, dates: str,
             flex: int, notes: str) -> None:
    """Add a place: shield plan wish add "Orlando" --airport MCO --days 4-7 --season spring,
    or with your own dates: shield plan wish add "Las Vegas" --airport LAS --dates "2027-03-12 to 2027-03-16"."""
    from shield.planning.prefs import add_wish

    entry = {"place": place.strip(), "airport": [a.upper() for a in airport], "days": "" if dates else days,
             "season": [] if dates else list(season), "country": country, "dates": dates.strip(), "flex": flex,
             "notes": notes}
    _edit_about(lambda text: add_wish(text, entry))
    click.echo(f"Added {place} to your wishlist (in about-me).")


@wish.command("remove")
@click.argument("place")
def wish_remove(place: str) -> None:
    """Remove a place from the wishlist."""
    from shield.planning.prefs import remove_wish

    _edit_about(lambda text: remove_wish(text, place))
    click.echo(f"Removed {place}.")


@plan.command("key")
@click.option("--remove", is_flag=True, help="Remove the key: flight prices stop.")
def key_cmd(remove: bool) -> None:
    """Add your flight-price key (SerpApi). Typed, not shown; kept in the Keychain."""
    from shield.planning import fares

    if remove:
        fares.remove_key()
        click.echo("Flight-price key removed: no more price checks.")
        return
    key = click.prompt("SerpApi key (from serpapi.com, Account, API key)", hide_input=True).strip()
    if len(key) < 20:
        raise click.ClickException("That doesn't look like a key.")
    click.echo(f"Saved in {fares.set_key(key)}. Prices are checked in the background; try now: shield plan check --dry-run")


@plan.command("budget")
@click.argument("searches", type=int, required=False)
def budget_cmd(searches: int) -> None:
    """Most flight searches a month (default 100)."""
    from shield.planning import fares

    store = fares.FareStore()
    if searches is not None:
        if searches < 0:
            raise click.ClickException("Use 0 or more.")
        store.set_meta("budget", str(searches))
    click.echo(f"Budget: {store.budget()} searches a month; {store.used_this_month(date.today())} used this month.")


@plan.command("check")
@click.option("--dry-run", is_flag=True, help="Show what would be sent, and send nothing.")
@click.option("--now", "every", is_flag=True, help="Check every trip being watched, even if checked recently (uses the budget).")
def check_cmd(dry_run: bool, every: bool) -> None:
    """Check due flight prices now (within the budget)."""
    from shield.ontology.store import get_store
    from shield.planning import breaks, fares, prefs

    store, today = get_store(), date.today()
    fare_store = fares.FareStore()
    found = breaks.find(store, today)
    watch_list = fares.watches(found, prefs.wishes(), prefs.home_airports(store))
    travellers = prefs.travellers(store, today)
    due = fares.due(watch_list, fare_store, today, every=every)
    if not watch_list:
        click.echo("Nothing to watch: needs a home airport, a wishlist place with an airport, and a break it suits.")
        return
    if dry_run or not fares.get_key():
        if not fares.get_key():
            click.echo("No key yet (shield plan key): this is what would be sent.")
        for w in due:
            click.echo(fares.shown_url(fares.request_url(w, travellers)))
        click.echo(f"{len(due)} of {len(watch_list)} watches due; nothing sent.")
        return
    for watch, obs in fares.check(watch_list, travellers, prefs.airlines(store), fare_store, today, every=every):
        click.echo(f"{watch.wish.place}, {watch.brk.name}:")
        for line in [obs.error] if obs.error else fares.fare_lines(obs):
            click.echo(f"  {line}")
    click.echo("See the advice: shield plan")


@plan.command("ready")
def ready_cmd() -> None:
    """Trips that are ready to book now: what to book, why, links, checklist."""
    from shield.planning import fares, plans

    data = plans.build()
    cards = [i.ready for p in data["plans"] for i in p.ideas if i.ready is not None]
    if not cards:
        from shield.planning import ready as ready_mod

        click.echo("Nothing is ready to book yet.")
        store = fares.FareStore()
        for p in data["plans"]:
            for i in p.ideas:
                if i.watch is not None and i.advice is not None:
                    click.echo(f"  {ready_mod.waiting(i.watch, i.advice, store, data['today'])}")
        return
    for c in cards:
        click.echo(f"Ready to book: {c.place}, {c.brk_name}")
        click.echo(f"  {c.summary()}")
        click.echo(f"  Why now: {c.why} Book by {fares._on(c.book_by)}.")
        for o in c.others:
            click.echo(f"  Also: {o}")
        for link in c.links:
            click.echo(f"  {link['label']}: {link['url']}")
        for item in c.checklist:
            click.echo(f"  [ ] {item}")
        click.echo(f'  Booked it? shield plan booked "{c.place}" --break "{c.brk_name}"')


@plan.command("booked")
@click.argument("place")
@click.option("--break", "brk", default="", help="Which break (name or part of it); the next one the place suits if left out.")
@click.option("--undo", is_flag=True, help="Not booked after all: resume checks.")
def booked_cmd(place: str, brk: str, undo: bool) -> None:
    """Mark a trip booked: SHIELD stops checking prices for that break."""
    from shield.planning import fares, plans, ready

    store = fares.FareStore()
    data = plans.build(fare_store=store)
    for p in data["plans"]:
        if brk and brk.casefold() not in p.brk.name.casefold():
            continue
        for i in p.ideas:
            if i.watch is not None and i.wish.place.casefold() == place.casefold():
                ready.decide(store, i.watch, "undo" if undo else "booked")
                click.echo(f"{'Checks resumed for' if undo else 'Booked:'} {i.wish.place}, {p.brk.name}."
                           + ("" if undo else " No more price checks for this break."))
                return
    raise click.ClickException(f"No watched trip to {place}{' for ' + brk if brk else ''}. See: shield plan")


@plan.command("dates")
@click.argument("place")
@click.option("--break", "brk", default="", help="Which break (name or part of it).")
@click.option("--use", "use", default="", help="Watch the trip leaving on this date (YYYY-MM-DD) from now on.")
@click.option("--yes", is_flag=True, help="Don't ask before spending searches.")
def dates_cmd(place: str, brk: str, use: str, yes: bool) -> None:
    """Price other dates inside the break for one trip (up to 4 searches), or pick dates to watch."""
    from shield.ontology.store import get_store
    from shield.planning import fares, plans, prefs

    store = fares.FareStore()
    data = plans.build(fare_store=store)
    watch = next((i.watch for p in data["plans"] if not brk or brk.casefold() in p.brk.name.casefold()
                  for i in p.ideas if i.watch is not None and i.wish.place.casefold() == place.casefold()), None)
    if watch is None:
        raise click.ClickException(f"No watched trip to {place}{' for ' + brk if brk else ''}. See: shield plan")
    if use:
        rows = {r["depart"]: r for r in fares.date_results(watch, store, data["today"], days=30)}
        row = rows.get(use)
        try:
            day = date.fromisoformat(use)
        except ValueError as exc:
            raise click.ClickException("Use YYYY-MM-DD.") from exc
        length = (row["days"] if row else (watch.ret - watch.depart).days + 1)
        from datetime import timedelta

        try:
            fares.choose_dates(store, watch.brk, watch.wish, day, day + timedelta(days=length - 1))
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
        click.echo(f"Watching {place} from {fares._on(day)} for {length} days.")
        return
    options = fares.date_options(watch.brk, watch.wish, (watch.depart, watch.ret))
    left = store.budget() - store.used_this_month(data["today"])
    click.echo(f"Other dates for {watch.wish.place}, {watch.brk.name}: " + ", ".join(f"{fares._on(a)}-{fares._on(b)}" for a, b in options))
    if not yes and not click.confirm(f"Uses {min(len(options), max(left, 0))} of your {left} searches left this month. Go?", default=True):
        return
    about = get_store()
    try:
        fares.check_dates(watch, prefs.travellers(about, data["today"]), prefs.airlines(about), store, data["today"])
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    for r in fares.date_results(watch, store, data["today"]):
        mark = " (watching)" if r["current"] else ""
        price = r["error"] or f"{fares._money(r['price'])} {fares._stops(r['stops'])} on {r['airline']}"
        click.echo(f"  {r['depart']} to {r['return']}, {r['days']} days: {price}{mark}")
    click.echo(f'Watch other dates: shield plan dates "{watch.wish.place}" --use YYYY-MM-DD')


@plan.command("miles")
@click.argument("place")
@click.option("--break", "brk", default="", help="Which break or trip (name or part of it).")
@click.option("--united", type=int, default=None, help="United miles per person, round trip, as seen on united.com.")
@click.option("--american", type=int, default=None, help="American miles per person, round trip, as seen on aa.com.")
@click.option("--taxes", type=float, default=0.0, help="Taxes and fees per person in dollars (with --united or --american).")
def miles_cmd(place: str, brk: str, united: Optional[int], american: Optional[int], taxes: float) -> None:
    """Miles vs cash on United and American: award search links, and the value of the miles you note."""
    from shield.ontology.store import get_store
    from shield.planning import fares, miles, plans, prefs

    store = fares.FareStore()
    data = plans.build(fare_store=store)
    watch = next((i.watch for p in data["plans"] if not brk or brk.casefold() in p.brk.name.casefold()
                  for i in p.ideas if i.watch is not None and i.wish.place.casefold() == place.casefold()), None)
    if watch is None:
        raise click.ClickException(f"No watched trip to {place}{' for ' + brk if brk else ''}. See: shield plan")
    try:
        if united is not None:
            miles.record(store, watch, "united", united, taxes)
        if american is not None:
            miles.record(store, watch, "american", american, taxes)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    travellers = prefs.travellers(get_store(), data["today"])
    click.echo(f"{watch.wish.place}, {watch.brk.name}: {watch.depart} to {watch.ret}, {travellers.seats} travelling")
    for line in miles.lines(watch, travellers, store):
        click.echo(f"  {line}")
    for r in miles.options(watch, travellers, store):
        click.echo(f"  Search {r['program']} awards: {r['link']}")
    click.echo(f'Note a price: shield plan miles "{watch.wish.place}" --united 25000 --taxes 5.60')
