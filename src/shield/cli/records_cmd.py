# ruff: noqa: E501
"""``shield records``: the Layer-3 records (documents now), encrypted on this Mac.

Not ``shield vault``, which stores API credentials."""

from __future__ import annotations

from datetime import date

import click


def _store():
    from shield.records.store import get_records

    return get_records()


def _fail(exc: Exception) -> None:
    raise click.ClickException(str(exc))


def _people() -> list:
    """Names from about-me, for "whose is it?" (empty if about-me isn't set up)."""
    try:
        from shield.ontology.live import refresh
        from shield.ontology.store import get_store

        refresh()
        return [e.name for e in get_store().entities("person") if not e.is_me]
    except Exception:  # noqa: BLE001 - records work without about-me
        return []


def _resolve(text: str):  # noqa: ANN202
    """("me" or the about-me name, known?) for what was typed: a name, an alias, "me", "my wife"."""
    text = (text or "").strip()
    if text.lower() in ("", "me", "myself", "i", "mine"):
        return "me", True
    try:
        from shield.ontology.live import refresh
        from shield.ontology.store import get_store

        refresh()
        entity = get_store().resolve(text)
    except Exception:  # noqa: BLE001
        entity = None
    if entity is None:
        return text, False
    return ("me" if entity.is_me else entity.name), True


def _whose(given) -> str:  # noqa: ANN001
    """Ask whose document it is (unless --whose was given), and check the name against about-me."""
    if given is None:
        people = _people()
        choices = ["me", *people]
        click.echo("Whose is it?")
        for i, name in enumerate(choices, 1):
            click.echo(f"  {i}. {name}")
        if not people:
            click.echo("  (or type a name; add your family to about-me.toml to pick them here)")
        answer = click.prompt("Number or name", default="1")
        given = choices[int(answer) - 1] if answer.isdigit() and 1 <= int(answer) <= len(choices) else answer
    whose, known = _resolve(given)
    if not known and not click.confirm(f"{whose!r} isn't anyone in about-me.toml. Use it anyway?", default=False):
        raise click.ClickException("Nothing added. Use a name (or alias) from about-me.toml, or \"me\".")
    return whose


def _row(d) -> str:  # noqa: ANN001
    extra = " ".join(x for x in (d.category, f"priority date {d.priority_date}" if d.priority_date else "", d.country,
                                 f"issued {d.issued}" if d.issued else "") if x)
    marks = " ".join(x for x in ("number on file" if d.has_number else "", "notes" if d.has_notes else "") if x)
    return f"  #{d.id:<3} {d.name:<34} {d.whose:<14} {('expires ' + d.expires) if d.expires else 'no expiry':<19} {extra}  {marks}".rstrip()


@click.group()
def records() -> None:
    """Passports, visas, I-94, licenses... encrypted on this Mac (never in git, never sent)."""


@records.command("add")
@click.argument("kind")
@click.option("--whose", default=None, help="Whose document: me, or a name or alias from about-me (asked if left out).")
@click.option("--country", default="", help="Issuing country or state, e.g. India, NJ.")
@click.option("--label", default="", help="Your own name for it, e.g. 'H-1B visa stamp'.")
@click.option("--issued", default="", help="Issue date, YYYY-MM-DD.")
@click.option("--expires", default="", help="Expiry date, YYYY-MM-DD.")
@click.option("--remind", default="6,3,1", show_default=True, help="Months before expiry to remind you.")
@click.option("--no-number", is_flag=True, help="Don't ask for the document number.")
@click.option("--priority-date", default="", help="I-140: the priority date, YYYY-MM-DD (on the I-797 approval notice).")
@click.option("--category", default="", help="I-140: EB-1, EB-2 or EB-3.")
def add_cmd(kind, whose, country, label, issued, expires, remind, no_number, priority_date, category) -> None:  # noqa: ANN001
    """Add a document. KIND: passport, us_visa, i94, i797, ead, green_card, canada_visa,
    eta, drivers_license, state_id, global_entry, oci, i140, i485, other.

    I-140: --priority-date, --category (EB-2...), --country = country of
    chargeability (usually your country of birth), --issued = approval date.

    The number is asked for with hidden typing (not as an option, so it
    never lands in your shell history), then encrypted."""
    from shield.records.store import RecordsError, kind_of

    try:
        kind = kind_of(kind)
    except RecordsError as exc:
        _fail(exc)
    whose = _whose(whose)
    same = [d for d in _store().documents(whose) if d.kind == kind]
    if same and not click.confirm(f"{whose} already has {same[0].name} #{same[0].id}"
                                  + (f" (expires {same[0].expires})" if same[0].expires else "")
                                  + ". Add another one?", default=False):
        raise click.ClickException(f"Nothing added. To update it: shield records edit {same[0].id} expires=YYYY-MM-DD")
    if kind == "i140":
        priority_date = priority_date or click.prompt("Priority date (YYYY-MM-DD)", default="", show_default=False)
        category = category or click.prompt("Category (EB-1, EB-2 or EB-3)", default="", show_default=False)
        country = country or click.prompt("Country of chargeability (usually country of birth)", default="", show_default=False)
    if not expires and kind not in ("i140", "i485"):
        expires = click.prompt("Expiry date (YYYY-MM-DD, Enter if none)", default="", show_default=False)
    number = "" if no_number else click.prompt("Receipt number (hidden, Enter to skip)" if kind in ("i140", "i485")
                                               else "Document number (hidden, Enter to skip)", default="",
                                               hide_input=True, show_default=False)
    notes = click.prompt("Notes (hidden, encrypted; Enter to skip)", default="", hide_input=True, show_default=False)
    try:
        doc = _store().add(kind, whose=whose, country=country, label=label, issued=issued, expires=expires,
                           number=number, notes=notes, remind=remind, priority_date=priority_date, category=category)
    except RecordsError as exc:
        _fail(exc)
    click.echo(f"Added #{doc.id}: {doc.name} for {doc.whose}" + (f", expires {doc.expires}" if doc.expires else "") +
               (". Number encrypted." if doc.has_number else "."))


@records.command("list")
@click.option("--whose", default="", help="Only this person's documents.")
def list_cmd(whose: str) -> None:
    """Everything on file (numbers are never shown here)."""
    docs = _store().documents(whose)
    if not docs:
        click.echo("Nothing in records yet. Start with: shield records add passport")
        return
    for d in docs:
        click.echo(_row(d))


@records.command("show")
@click.argument("doc_id", type=int)
@click.option("--reveal", is_flag=True, help="Also show the number and notes (logged).")
def show_cmd(doc_id: int, reveal: bool) -> None:
    """One document; --reveal decrypts its number and notes."""
    from shield.records.store import RecordsError

    try:
        store = _store()
        click.echo(_row(store.get(doc_id)))
        if reveal:
            secret = store.reveal(doc_id)
            click.echo(f"  number: {secret['number'] or '(none)'}")
            if secret["notes"]:
                click.echo(f"  notes:  {secret['notes']}")
    except RecordsError as exc:
        _fail(exc)


@records.command("edit")
@click.argument("doc_id", type=int)
@click.argument("changes", nargs=-1, required=True)
def edit_cmd(doc_id: int, changes) -> None:  # noqa: ANN001
    """Change fields: shield records edit 3 expires=2031-05-01 remind=6,1
    (number= or notes= with no value asks for it hidden)."""
    from shield.records.store import RecordsError

    fields = {}
    for change in changes:
        if "=" not in change:
            _fail(click.ClickException(f"{change!r}: use field=value."))
        key, value = change.split("=", 1)
        key = key.strip()
        if key in ("number", "notes") and not value:
            value = click.prompt(f"New {key} (hidden)", default="", hide_input=True, show_default=False)
        if key == "whose":
            value = _whose(value)
        fields[key] = value
    try:
        doc = _store().update(doc_id, **fields)
    except RecordsError as exc:
        _fail(exc)
    click.echo("Updated:")
    click.echo(_row(doc))


@records.command("remove")
@click.argument("doc_id", type=int)
@click.confirmation_option(prompt="Remove this document from records?")
def remove_cmd(doc_id: int) -> None:
    """Delete a document (the change log keeps that it was removed, not what it said)."""
    from shield.records.store import RecordsError

    try:
        doc = _store().remove(doc_id)
    except RecordsError as exc:
        _fail(exc)
    click.echo(f"Removed #{doc.id}: {doc.name} for {doc.whose}.")


@records.command("due")
@click.option("--months", default=6, show_default=True, help="Look this far ahead.")
def due_cmd(months: int) -> None:
    """What expires soon (or has expired): start these renewals."""
    from shield.records.rules import due

    items = due(_store(), date.today(), months)
    if not items:
        click.echo(f"Nothing expires in the next {months} months.")
        return
    click.echo(f"Expired or expiring in the next {months} months:")
    for item in items:
        click.echo(f"  #{item.document.id:<3} {item.text}")


@records.command("trip")
@click.argument("start")
@click.argument("end")
@click.option("--to", "destination", default="", help="Where: a country (e.g. Canada, India), or leave out for a US trip.")
@click.option("--who", multiple=True, help="Who travels (repeat); default everyone in records.")
def trip_cmd(start: str, end: str, destination: str, who) -> None:  # noqa: ANN001
    """Check documents for a trip: shield records trip 2027-04-12 2027-04-19 --to Canada"""
    from shield.records.rules import trip_check

    try:
        issues = trip_check(_store(), date.fromisoformat(start), date.fromisoformat(end), destination, list(who) or None)
    except ValueError as exc:
        _fail(exc)
    where = destination or "a US trip"
    if not issues:
        click.echo(f"Documents look fine for {where}, {start} to {end}.")
        return
    click.echo(f"{where}, {start} to {end}:")
    for issue in issues:
        click.echo(f"  [{issue.level}] {issue.whose}: {issue.text}")
    click.echo("These compare dates on file; they're not legal advice.")


@records.command("windows")
def windows_cmd() -> None:
    """Until when each person can travel abroad and come back, on what's on file."""
    from shield.records.rules import travel_windows

    windows = travel_windows(_store(), date.today())
    if not windows:
        click.echo("Nothing in records yet.")
        return
    for person, w in windows.items():
        until = w["international_until"]
        line = f"  {person}: international travel OK until {until}" if until else f"  {person}: {w['limited_by']}"
        if until:
            line += f" (limited by {w['limited_by']})"
        if w.get("canada_until"):
            line += f"; Canada until {w['canada_until']}"
        click.echo(line)


@records.command("status")
def status_cmd() -> None:
    """Where the records database is, where its key is, and the last changes."""
    import os
    import stat

    from shield.records import crypto
    from shield.records.store import folder

    store = _store()
    mode = stat.S_IMODE(os.stat(store.path).st_mode)
    click.echo(f"Records: {store.path} (mode {mode:o})")
    click.echo(f"Key:   {crypto.key_location(folder())}")
    click.echo(f"Documents: {len(store.documents())}")
    rows = store.changes(5)
    if rows:
        click.echo("Last changes:")
        for r in rows:
            click.echo(f"  {r['at']}  {r['action']:<7} #{r['document_id']}  {r['what']}")
