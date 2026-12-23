# ruff: noqa: E501
"""``shield about``: the people, places and responsibilities SHIELD knows."""

from __future__ import annotations

import os
import shutil
from datetime import date
from pathlib import Path

import click


@click.group("about")
def about() -> None:
    """About me: your people, places and responsibilities (on this Mac only)."""


@about.command("init")
def init() -> None:
    """Create ~/.shield/about-me.toml from the template to fill in."""
    from shield.ontology import aboutfile
    from shield.ontology.importer import about_path

    path = about_path()
    if path.exists() or aboutfile.encrypted():
        click.echo(f"{aboutfile.current_path()} already exists. Edit it, then: shield about import")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__).parents[1] / "ontology" / "about-me.example.toml", path)
    os.chmod(path, 0o600)
    click.echo(f"Created {path} (only you can read it).\nFill it in and save: SHIELD picks up each save by itself.\n"
               "To see how it was read: shield about check")


@about.command("import")
def import_cmd() -> None:
    """Check about-me.toml and load it (nothing changes if anything is wrong)."""
    from shield.ontology import aboutfile
    from shield.ontology.importer import import_file
    from shield.ontology.live import mark_loaded

    path = aboutfile.current_path()
    data = path.read_bytes() if path.exists() else b""
    result = import_file(path)
    if result.errors:
        click.echo("Nothing was changed. Fix these and run it again:")
        for error in result.errors:
            click.echo(f"  - {error}")
        raise SystemExit(1)
    mark_loaded(data)
    click.echo(
        f"Loaded {result.entities} people/places, {result.relations} relations, "
        f"{result.facts} facts and {result.responsibilities} responsibilities."
    )


@about.command("status")
def status() -> None:
    """Is the table up to date with about-me.toml? Any mistake waiting?"""
    from shield.ontology import aboutfile
    from shield.ontology.live import read_state, refresh

    path = aboutfile.current_path()
    if not path.exists():
        click.echo(f"No {path} yet. Start with: shield about init")
        return
    result = refresh(force=True, notify=False)
    state = read_state()
    from shield.ontology.store import get_store

    if result == "error" and not get_store().entities():
        click.echo(f"Nothing is loaded yet: {path.name} has a mistake, so Sam can't use it:")
        for error in state.get("errors", []):
            click.echo(f"  - {error}")
        click.echo("Fix it and save; it's picked up by itself. Details: shield about check")
    elif result == "error":
        click.echo(f"Your latest edit of {path.name} has a mistake, so the previous version is still in use:")
        for error in state.get("errors", []):
            click.echo(f"  - {error}")
        click.echo("Fix it and save; it's picked up by itself. Details: shield about check")
    else:
        click.echo(f"Up to date with {path.name} (loaded {state.get('loaded_at', 'earlier')}).")
    from shield.ontology.live import gaps

    found = gaps()
    if found:
        click.echo(f"{len(found)} kind(s) of question Sam couldn't answer from it: shield about gaps")


@about.command("gaps")
@click.option("-n", "limit", default=15, show_default=True, help="How many to show.")
def gaps_cmd(limit: int) -> None:
    """Questions about your people that the file couldn't answer: what to add next."""
    from shield.ontology.live import gaps

    found = gaps()
    if not found:
        click.echo("Nothing missing so far: every question about your people had an answer.")
        return
    click.echo("Asked, but not in about-me.toml yet (most asked first):")
    for group in found[:limit]:
        who = group["who"] or "?"
        attribute = group["attribute"] or "?"
        click.echo(f"  {group['count']}x  {who}: {attribute}   e.g. \"{group['examples'][-1]}\"")
        if attribute == "attends":
            click.echo(f"        add: relation = \"{who} attends this\" under the [[school]]")
        else:
            click.echo(f"        add: [[fact]] who = \"{who}\", attribute = \"{attribute}\", value or time = ...")
    click.echo("Once it's in the file (and saved), it drops off this list.")


@about.command("check")
@click.option("--days", default=7, show_default=True, help="How many days ahead to show.")
def check(days: int) -> None:
    """Check about-me.toml without loading it: how each entry was read, and the coming days."""
    import shutil
    from datetime import timedelta

    from shield.ontology.answers import spoken_time
    from shield.ontology.importer import check_file
    from shield.ontology.reminders import plan_day
    from shield.tools.personal_data import today_local

    result, warnings, store = check_file()
    try:
        if result.errors:
            click.echo("Errors (shield about import would refuse the file):")
            for error in result.errors:
                click.echo(f"  - {error}")
        if warnings:
            click.echo("Worth a look:")
            for warning in warnings:
                click.echo(f"  - {warning}")
        if store is None:
            raise SystemExit(1)
        click.echo(
            f"Read {result.entities} people/places, {result.relations} relations, "
            f"{result.facts} facts, {result.responsibilities} responsibilities."
        )
        click.echo("\nFacts:")
        for entity in store.entities():
            for f in store.facts(entity):
                when = f" at {spoken_time(f.at_time)}" if f.at_time else ""
                days_ = f" ({f.days})" if f.days else ""
                place = f" @ {f.place}" if f.place else ""
                value = f" {f.value}" if f.value else ""
                click.echo(f"  {entity.name}: {f.attribute}{value}{when}{days_}{place}")
            for f in store.dated_facts(entity, today_local(), today_local() + timedelta(days=366)):
                span = f.valid_from + (f" to {f.valid_to}" if f.valid_to else "")
                when = f" at {spoken_time(f.at_time)}" if f.at_time else ""
                value = f" {f.value}" if f.value else ""
                click.echo(f"  {entity.name}: {f.attribute}{value}{when} on {span}")
        today = today_local()
        owners = [store.me()] + [e for e in store.entities("person") if not e.is_me]
        for owner in owners:
            if owner is None:
                continue
            heading = "Your responsibilities" if owner.is_me else f"{owner.name}'s responsibilities"
            shown = False
            for offset in range(days):
                day = today + timedelta(days=offset)
                plans = plan_day(store, day, owner=None if owner.is_me else owner)
                if not plans:
                    continue
                if not shown:
                    click.echo(f"\n{heading}, the next {days} days:")
                    shown = True
                click.echo(f"  {day.strftime('%a %b %d')}:")
                for p in plans:
                    r = p.responsibility
                    when = spoken_time(p.at_time) if p.at_time else "any time"
                    extra = f"  [skipped: {p.skipped}]" if p.skipped else (f"  [{p.note}]" if p.note else "")
                    for_whom = f" (for {r.for_whom})" if r.for_whom else ""
                    for_whom += f" @ {p.place}" if p.place else ""
                    click.echo(f"    {when}: {r.title}{for_whom}{extra}")
        if not result.errors:
            click.echo("\nLooks good. It's picked up each time you save (or now: shield about import).")
    finally:
        if store is not None:
            path = store.db_path
            store.close()
            shutil.rmtree(path.parent, ignore_errors=True)
    if result.errors:
        raise SystemExit(1)


@about.command("links")
@click.option("--days", default=60, show_default=True, help="How far back to look at senders.")
@click.option("--ahead", default=21, show_default=True, help="How many calendar days ahead to link.")
@click.option("--propose", is_flag=True, help="Propose each suggested address for your approval.")
def links_cmd(days: int, ahead: int, propose: bool) -> None:
    """How mail and calendar link to your people and places, and senders
    worth linking (by name and address only; nothing is read from emails)."""
    from datetime import timedelta

    from shield.ontology import links
    from shield.ontology.live import refresh
    from shield.ontology.store import get_store
    from shield.tools.personal_data import today_local

    status = refresh(force=True, notify=False)
    store = get_store()
    if status == "error":
        from shield.ontology.live import read_state

        errors = read_state().get("errors", [])
        click.echo("about-me.toml has a mistake, so your latest edits aren't in use yet"
                   + (" (the previous version is):" if store.entities() else ":"))
        for error in errors[:3]:
            click.echo(f"  - {error}")
        click.echo("  Fix it and save (details: shield about check). Several addresses: email = [\"a@x.org\", \"@y.org\"].\n")
    if not store.entities():
        click.echo("about-me.toml is empty: nothing to link yet.")
        return
    try:
        from shield.connectors.apple_mail_search import recent_senders

        senders = recent_senders(days)
    except Exception as exc:  # noqa: BLE001
        senders = []
        click.echo(f"Mail: couldn't read it here ({exc}).")
    grouped: dict = {}
    for address, name, count in senders:  # tagged addresses (a+123@x) counted as one
        link = links.link_sender(address, name, store)
        if link.found:
            key = (links._plain(address), link.entities[0].name)
            if key in grouped:
                grouped[key][2] += count
            else:
                grouped[key] = [key[0], name, count, link]
    linked = list(grouped.values())
    click.echo(f"Mail from the last {days} days linked to about-me:")
    if not linked:
        click.echo("  none yet: add email facts (an address, or a domain like \"@school.example.org\").")
    for address, name, count, link in linked:
        click.echo(f"  {address} ({count}) -> {link.entities[0].name}" + (f", {link.area}" if link.area else "") + f" [by {link.via}]")

    suggestions = links.suggest_senders([(a, n) for a, n, _ in senders], store)
    if suggestions:
        click.echo("\nSenders that look like someone in about-me (not linked yet):")
        for s in suggestions:
            click.echo(f"  {s['seen']} -> {s['who']}: email = \"{s['value']}\"")
        if propose:
            _propose_links(suggestions)
        else:
            click.echo("  Add them yourself, or: shield about links --propose (you approve each one).")

    today = today_local()
    try:
        from shield.tools.personal_data import events_between

        events = events_between(today, today + timedelta(days=ahead))
    except Exception as exc:  # noqa: BLE001
        events = []
        click.echo(f"\nCalendar: couldn't read it here ({exc}).")
    click.echo(f"\nThe next {ahead} days on your calendar, linked:")
    shown = 0
    seen: set = set()
    for doc in events:
        about_ = (doc.metadata or {}).get("about") or {}
        if not about_:
            continue
        # The same event in several calendars (a shared calendar, Birthdays) shows once.
        key = (str((doc.metadata or {}).get("start", ""))[:10], (doc.title or "").casefold().replace("\u2019", "'"))
        if key in seen:
            continue
        seen.add(key)
        shown += 1
        bits = [b for b in (about_.get("responsibility") and f"responsibility \"{about_['responsibility']}\"",
                            ", ".join(about_.get("people") or []), about_.get("relative"),
                            about_.get("place") and f"at {about_['place']}",
                            about_.get("area") and f"area: {about_['area']}") if b]
        added = " (address from about-me)" if (doc.metadata or {}).get("location_from") == "about-me" else ""
        click.echo(f"  {str((doc.metadata or {}).get('start', ''))[:16]}  {doc.title}: {'; '.join(bits)}{added}")
    if not shown:
        click.echo("  none: events link by their title (\"Dance\" -> your dance responsibility), their place, or naming someone.")
    others = sum(1 for doc in events if not (doc.metadata or {}).get("about"))
    if others:
        click.echo(f"  ({others} other event{'s' if others != 1 else ''} didn't link to anything in about-me.)")


def _propose_links(suggestions: list) -> None:
    import json

    from shield.actions.store import get_store as actions
    from shield.ontology import changes

    for s in suggestions:
        block = f"[[fact]]\nwho = {json.dumps(s['who'])}\nattribute = \"email\"\nvalue = {json.dumps(s['value'])}\n"
        errors = changes.check(block)
        if errors:
            click.echo(f"  skipped {s['value']}: {errors[0]}")
            continue
        description = f"{s['who']}'s email: {s['value']}"
        action = actions().propose(
            changes.KIND, {"block": block, "description": description}, description,
            warnings=["Suggested from a sender's name and address in your mail; check it's really them."],
            provenance={"from": "mail senders", "sender": s["seen"]},
        )
        click.echo(f"  proposed: {description} (shield actions approve {action.id})")


@about.command("area")
@click.argument("name", required=False)
@click.option("--days", default=7, show_default=True, help="How many days ahead.")
def area_cmd(name: str | None, days: int) -> None:
    """One life area: special days, responsibilities, linked events and mail.
    Without a name: the areas and who's in each."""
    from datetime import timedelta

    from shield.ontology import areas
    from shield.ontology.live import refresh
    from shield.ontology.store import get_store
    from shield.tools.personal_data import today_local

    refresh(notify=False)
    store = get_store()
    if not name:
        for key, members in areas.areas_of(store):
            who = ", ".join(e.name for e in members) or "-"
            click.echo(f"{key}: {store.vocab.areas[key]}\n  people and places: {who}")
        click.echo("\nshield about area school   (or ask Sam: \"what's going on with school this week?\")")
        return
    found = areas.find_area(name, store)
    if found is None:
        raise click.ClickException(f"No area called {name!r}. Areas: {', '.join(store.vocab.areas)}.")
    today = today_local()
    click.echo(areas.overview(found, today, today + timedelta(days=days), store, today).text(today))


@about.command("labels")
def labels_cmd() -> None:
    """What's labelled private, and where it may appear (lock screen, cloud)."""
    from shield.ontology import labels
    from shield.ontology.live import refresh
    from shield.ontology.store import get_store

    refresh(notify=False)
    store = get_store()
    defined = labels.defined(store)
    if not defined:
        click.echo("No labels defined (vocabulary.toml [labels]).")
        return
    carried: dict = {name: [] for name in defined}
    for entity in store.entities():
        for name in sorted(labels.entity_labels(store, entity, defined)):
            carried[name].append(entity.name)
    values: dict = {name: set() for name in defined}
    for term in labels.terms(store):
        if term.entity is None:
            for name in term.labels:
                values[name].add(term.attribute.replace("_", " "))
    for name, label in defined.items():
        click.echo(f"{name}: {label.meaning}")
        click.echo(f"  lock screen: {label.lock_screen}   cloud: {label.cloud}")
        if carried[name]:
            click.echo(f"  people and places: {', '.join(carried[name])}")
        if values[name]:
            click.echo(f"  values: {', '.join(sorted(values[name]))}")
        if label.words:
            click.echo(f"  words: {', '.join(label.words)}")
    for problem in labels.problems(store):
        click.echo(f"Problem: {problem}")
    click.echo("\nChange a rule in ~/.shield/vocabulary.toml, e.g. [labels.health] lock_screen = \"mask\".")


@about.command("tidy")
@click.option("--dry-run", is_flag=True, help="Only show what would go.")
def tidy_cmd(dry_run: bool) -> None:
    """Take out past special days Sam added (the server does this daily)."""
    from shield.ontology.changes import KEEP_DAYS, tidy

    done = tidy(dry_run=dry_run)
    if done.removed:
        head = "Would remove" if dry_run else "Removed"
        click.echo(f"{head} these past special days Sam added (ended over {KEEP_DAYS} days ago):")
        for block in done.removed:
            click.echo(f"  - {block.describe()}")
        if done.backup:
            click.echo(f"Backup: ~/.shield/backups/{done.backup}")
    else:
        click.echo("Nothing of Sam's to tidy: no past special days it added.")
    if done.yours:
        click.echo("\nPast special days you wrote yourself (left alone; delete them when you like):")
        for item in done.yours:
            click.echo(f"  - {item}")


@about.command("show")
def show() -> None:
    """Everything in the about-me store."""
    from shield.ontology.answers import describe
    from shield.ontology.store import get_store

    store = get_store()
    entities = store.entities()
    if not entities:
        click.echo("Nothing yet. Start with: shield about init")
        return
    for entity in entities:
        profile = store.profile(entity)
        aliases = f"  (also: {', '.join(profile.aliases)})" if profile.aliases else ""
        click.echo(f"[{entity.type}] {entity.name}{' (you)' if entity.is_me else ''}{aliases}")
        if not entity.is_me:
            click.echo(f"    {describe(store, entity)}")
    items = store.responsibilities()
    if items:
        click.echo("\nResponsibilities:")
        for r in items:
            when = " ".join(x for x in (r.cadence.replace("twice_yearly", "twice a year"), r.days, r.at_time, r.due) if x)
            click.echo(f"  [{r.importance}] {r.title}  ({when}){' for ' + r.for_whom if r.for_whom else ''}"
                       f"{' - ' + r.owner if r.owner else ''}")


@about.command("ask")
@click.argument("question", nargs=-1, required=True)
def ask(question: tuple) -> None:
    """Ask a question the about-me store can answer, e.g. "when is the bus?"."""
    from shield.ontology.answers import answer

    found = answer(" ".join(question), date.today())
    click.echo(found.text if found else "That isn't something the about-me store answers.")


@about.command("vocab")
def vocab() -> None:
    """The functional sheet: what each type, relation and attribute means."""
    from shield.ontology.store import load_vocabulary

    v = load_vocabulary()
    click.echo("Types:")
    for k, d in v.types.items():
        click.echo(f"  {k:<14} {d}")
    click.echo("Relations:")
    for k, r in v.relations.items():
        extra = " (both ways)" if r.get("symmetric") else (f" (inverse: {r['inverse']})" if r.get("inverse") else "")
        click.echo(f"  {k:<14} {r.get('subject')} -> {r.get('object')}: {r.get('meaning', '')}{extra}")
    click.echo("Attributes:")
    for k, d in v.attributes.items():
        click.echo(f"  {k:<14} {d}")
    click.echo("Areas:")
    for k, d in v.areas.items():
        click.echo(f"  {k:<14} {d}")


# -- encryption ----------------------------------------------------------------------------


@about.command("encrypt")
def encrypt_cmd() -> None:
    """Encrypt about-me.toml on this Mac (then edit it with: shield about edit)."""
    from shield.ontology import aboutfile
    from shield.security import master_key

    try:
        done = aboutfile.encrypt_now()
    except RuntimeError as exc:
        raise click.ClickException(str(exc))
    if done.get("already"):
        click.echo(f"Already encrypted: {aboutfile.enc_path()}")
        return
    click.echo(f"Encrypted: {aboutfile.enc_path()} (key: {master_key.location()}, {master_key.fingerprint()}).")
    click.echo("The plain about-me.toml was overwritten and deleted"
               + (f"; {done['backups']} backup copies encrypted too" if done["backups"] else "")
               + ("; the about-me database is now kept in memory only." if done["database"] else "."))
    click.echo("Edit it with: shield about edit\nSave your recovery code if you haven't: shield keys recovery")


@about.command("edit")
def edit_cmd() -> None:
    """Edit the encrypted about-me in your editor; it's checked, encrypted again and the copy wiped."""
    import subprocess
    import sys

    from shield.ontology import aboutfile
    from shield.ontology.importer import check_file

    if not aboutfile.encrypted():
        raise click.ClickException(f"about-me isn't encrypted; edit {aboutfile.plain_path()} directly "
                                   "(or encrypt it first: shield about encrypt).")
    original = aboutfile.read()
    with aboutfile.scratch_dir("edit-") as scratch:
        copy = Path(scratch) / "about-me.toml"
        fd = os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(original)
        try:
            while True:
                editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
                if editor:
                    subprocess.run([*editor.split(), str(copy)], check=False)
                elif sys.platform == "darwin":
                    click.echo("Opening in TextEdit. Save, then close the window (Cmd-W) to finish.")
                    subprocess.run(["open", "-W", "-n", "-e", str(copy)], check=False)
                else:
                    subprocess.run(["nano", str(copy)], check=False)
                text = copy.read_text(encoding="utf-8")
                if text == original:
                    click.echo("No changes.")
                    return
                result, _warnings, store = check_file(copy)
                if store is not None:
                    scratch_db = store.db_path
                    store.close()
                    shutil.rmtree(scratch_db.parent, ignore_errors=True)
                if not result.errors:
                    break
                click.echo("That version has mistakes:")
                for error in result.errors[:10]:
                    click.echo(f"  - {error}")
                if not click.confirm("Edit again?", default=True):
                    click.echo("Nothing was changed.")
                    return
            from shield.ontology import live

            aboutfile.write(text)
            live.refresh(force=True, notify=False)
            click.echo(f"Saved and encrypted. Loaded {result.entities} people/places, {result.facts} facts, "
                       f"{result.responsibilities} responsibilities.")
        finally:
            aboutfile.wipe(copy)


@about.command("decrypt")
@click.argument("dest", type=click.Path(path_type=Path))
def decrypt_cmd(dest: Path) -> None:
    """Write a plain copy of the encrypted about-me to DEST (careful where you put it)."""
    from shield.ontology import aboutfile

    if not aboutfile.encrypted():
        raise click.ClickException("about-me isn't encrypted.")
    try:
        aboutfile.decrypt_to(dest)
    except RuntimeError as exc:
        raise click.ClickException(str(exc))
    click.echo(f"Wrote a plain copy to {dest} (mode 600). Delete it when you're done; SHIELD keeps using the encrypted file.")
