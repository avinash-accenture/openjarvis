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
    from shield.ontology.importer import about_path

    path = about_path()
    if path.exists():
        click.echo(f"{path} already exists. Edit it, then: shield about import")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__).parents[1] / "ontology" / "about-me.example.toml", path)
    os.chmod(path, 0o600)
    click.echo(f"Created {path} (only you can read it).\nFill it in, then: shield about import")


@about.command("import")
def import_cmd() -> None:
    """Check about-me.toml and load it (nothing changes if anything is wrong)."""
    from shield.ontology.importer import about_path, import_file

    result = import_file(about_path())
    if result.errors:
        click.echo("Nothing was changed. Fix these and run it again:")
        for error in result.errors:
            click.echo(f"  - {error}")
        raise SystemExit(1)
    click.echo(
        f"Loaded {result.entities} people/places, {result.relations} relations, "
        f"{result.facts} facts and {result.responsibilities} responsibilities."
    )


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
            when = " ".join(x for x in (r.cadence, r.days, r.at_time, r.due) if x)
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
