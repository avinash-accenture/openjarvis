# ruff: noqa: E501
"""``shield chief``: the Chief of Staff's official sources, rules and news."""

from __future__ import annotations

import click


@click.group()
def chief() -> None:
    """Official sources, the rules checked against them, and news that matches your documents."""


@chief.command("refresh")
def refresh_cmd() -> None:
    """Read the official sources now, re-check every rule, collect news."""
    from shield.chief.refresh import refresh

    report = refresh()
    for sid in report.read:
        click.echo(f"  read     {sid}" + ("  (changed since last time)" if sid in report.changed else ""))
    for sid, error in report.failed.items():
        click.echo(f"  FAILED   {sid}: {error}")
    for rid, result in report.rules.items():
        line = f"  rule     {rid}: {result['status']}"
        if result["missing"]:
            line += f" - wording no longer on the page: {len(result['missing'])} phrase(s); see shield chief rules"
        click.echo(line)
    click.echo(f"{len(report.news_new)} new official update(s) matching your documents" + (": shield chief news" if report.news_new else "."))


@chief.command("rules")
def rules_cmd() -> None:
    """Each rule, the sources it cites, and whether its wording is still on them."""
    from shield.chief import rules

    srcs = rules.sources()
    for rule in rules.load().values():
        st = rules.status(rule.id)
        click.echo(f"{rule.id}: {rule.title} [{st['status']}{' ' + st['checked_at'][:10] if st.get('checked_at') else ''}]")
        click.echo(f"  {rule.short}")
        for c in rule.citations:
            s = srcs.get(c["source"], {})
            click.echo(f"  source: {s.get('title', c['source'])}\n          {s.get('url', '')}")
        for phrase in st.get("missing", []):
            click.echo(f"  NO LONGER ON THE PAGE: \"{phrase}\"")
        if st["status"] == "unverified":
            click.echo("  not checked yet on this Mac: shield chief refresh")


@chief.command("sources")
def sources_cmd() -> None:
    """The official sources and when each was last read."""
    from shield.chief import kb, rules

    store = kb.get_kb() if kb.exists() else None
    for sid, s in rules.sources().items():
        last = store.latest(sid, ok_only=False) if store else None
        when = f"{last['fetched_at'][:16]} {'ok' if last['ok'] else 'FAILED: ' + (last['error'] or '')}" if last else "never read"
        click.echo(f"{sid}: {s['title']} ({s['publisher']})\n  {s['url']}\n  last read: {when}")


@chief.command("news")
@click.option("--all", "show_all", is_flag=True, help="Every collected item, not only those matching your documents.")
@click.option("--limit", default=15, show_default=True)
def news_cmd(show_all: bool, limit: int) -> None:
    """Official updates (USCIS, Federal Register) that match the documents in records."""
    from shield.chief import kb

    if not kb.exists():
        raise click.ClickException("Nothing read yet: shield chief refresh")
    items = kb.get_kb().news(limit=limit, matched_only=not show_all)
    if not items:
        click.echo("No matching official updates yet.")
    for n in items:
        tag = f"  [{', '.join(n['matched'])}]" if n["matched"] else ""
        click.echo(f"{n['published'][:10]}  {n['title']}{tag}\n            {n['url']}")


def _local_engine():  # noqa: ANN202
    """(engine, model) for the local model, or (None, "") to quote sources instead."""
    try:
        from shield.core.config import load_config
        from shield.engine import get_engine
        from shield.intelligence.model_catalog import register_builtin_models

        register_builtin_models()
        config = load_config()
        model = config.intelligence.default_model or ""
        found = get_engine(config, config.intelligence.preferred_engine or None, model=model or None)
        if found is None:
            return None, ""
        return found[1], model
    except Exception:  # noqa: BLE001
        return None, ""


@chief.command("ask")
@click.argument("question", nargs=-1, required=True)
@click.option("--offline", is_flag=True, help="Use only what's already in memory; don't look anything up.")
@click.option("--no-model", is_flag=True, help="Quote the official passages instead of having the local model write an answer.")
def ask_cmd(question: tuple, offline: bool, no_model: bool) -> None:
    """Ask the Chief of Staff an immigration or travel question."""
    from shield.chief.agent import ChiefOfStaff

    engine, model = (None, "") if no_model else _local_engine()
    found = ChiefOfStaff(engine, model, online=False if offline else None).answer(" ".join(question))
    click.echo(found.text)
    if found.looked_up:
        click.echo(f"\n(Looked up online with only: \"{found.looked_up}\". All of it: shield chief outbound)")


@chief.command("memory")
@click.option("--pages", is_flag=True, help="List the pages it has learned.")
def memory_cmd(pages: bool) -> None:
    """What the Chief of Staff has learned: pages, passages, topics and links."""
    from shield.chief.memory import get_memory

    mem = get_memory()
    s = mem.stats()
    click.echo(f"{s['pages']} official pages, {s['passages']} passages ({s['with_vectors']} with vectors), "
               f"{s['topics']} topics, {s['links']} links between topics.")
    if mem.embed is None:
        click.echo("Search by meaning is off: run `ollama pull nomic-embed-text` to turn it on (keywords and the graph still work).")
    top = mem.top_topics(12)
    if top:
        click.echo("Most mentioned: " + ", ".join(f"{name} ({n})" for _, name, n in top))
    if pages:
        for p in mem.pages(50):
            click.echo(f"  {p['fetched_at'][:10]}  {p['publisher'] or ''}: {p['title'] or p['url']}\n              {p['url']}")


@chief.command("outbound")
@click.option("--limit", default=30, show_default=True)
def outbound_cmd(limit: int) -> None:
    """Exactly what the Chief of Staff sent out: each query and page address."""
    from shield.chief import kb

    if not kb.exists():
        click.echo("Nothing has been sent.")
        return
    rows = kb.get_kb().outbound(limit)
    if not rows:
        click.echo("Nothing has been sent.")
    for r in rows:
        click.echo(f"{r['at'][:19]}  {r['destination']:<24} {r['sent']}")


@chief.command("learn")
@click.argument("url")
def learn_cmd(url: str) -> None:
    """Add an official page (uscis.gov, state.gov, cbp.gov, ecfr.gov, federalregister.gov, canada.ca) to memory."""
    from shield.chief import search
    from shield.chief.memory import get_memory
    from shield.chief.refresh import fetch

    if not search.allowed(url):
        raise click.ClickException("Only official pages (https) on: " + ", ".join(search.HOSTS))
    n = search.learn_page(url, get_memory(), fetch, source="added by you")
    click.echo(f"Learned {n} passages." if n else "Already up to date.")


@chief.group("i485", invoke_without_command=True)
@click.pass_context
def i485_cmd(ctx: click.Context) -> None:
    """Green card filing: is your priority date current, and what to prepare."""
    if ctx.invoked_subcommand is not None:
        return
    from datetime import date

    from shield.chief import i485

    today = date.today()
    click.echo("\n".join(i485.when_lines(today)))
    click.echo("")
    click.echo("\n".join(i485.checklist_lines(today)))
    click.echo("Not legal advice: confirm with your immigration attorney.")


def _mark(item: str, whose: str, status: str) -> None:
    from shield.chief import i485
    from shield.records.store import RecordsError, get_records

    known = {i.id for i in i485.items()} | {i485.APPLICANT}
    if item not in known:
        raise click.ClickException(f"Unknown item {item!r}. Items: {', '.join(sorted(known))}")
    if whose != "me":  # never prompts: the name must be someone in about-me or records
        from shield.cli.records_cmd import _resolve

        resolved, known = _resolve(whose)
        family = sorted({d.whose for d in get_records().documents()})
        match = next((p for p in family if p.casefold() == resolved.casefold()), None)
        if match is None and not known:
            raise click.ClickException(f"{whose!r} isn't in about-me or records. People: {', '.join(family)}")
        whose = match or resolved
    try:
        get_records().set_checklist(whose, item, status)
    except RecordsError as exc:
        raise click.ClickException(str(exc)) from exc
    if item == i485.APPLICANT:
        click.echo(f"{whose}: " + ("left out of the I-485 checklist." if status == "not needed" else "back on the I-485 checklist."))
    else:
        click.echo(f"{item} for {whose}: {status}.")


@i485_cmd.command("not-filing")
@click.option("--whose", required=True, help="A name or alias from about-me.")
def i485_not_filing(whose: str) -> None:
    """Leave someone out of the I-485 checklist (US citizens are left out already)."""
    from shield.chief.i485 import APPLICANT

    _mark(APPLICANT, whose, "not needed")


@i485_cmd.command("filing")
@click.option("--whose", required=True, help="A name or alias from about-me.")
def i485_filing(whose: str) -> None:
    """Put someone back on the I-485 checklist."""
    from shield.chief.i485 import APPLICANT

    _mark(APPLICANT, whose, "todo")


@i485_cmd.command("ready")
@click.argument("item")
@click.option("--whose", default="me", show_default=True, help="Whose: me, or a name or alias from about-me.")
def i485_ready(item: str, whose: str) -> None:
    """Mark a checklist item ready (e.g. medical, birth_certificate)."""
    _mark(item, whose, "ready")


@i485_cmd.command("todo")
@click.argument("item")
@click.option("--whose", default="me", show_default=True)
def i485_todo(item: str, whose: str) -> None:
    """Mark a checklist item as still to do."""
    _mark(item, whose, "todo")


@i485_cmd.command("skip")
@click.argument("item")
@click.option("--whose", default="me", show_default=True)
def i485_skip(item: str, whose: str) -> None:
    """Mark a checklist item as not needed for this person."""
    _mark(item, whose, "not needed")


@chief.command("timeline")
@click.argument("question", nargs=-1)
@click.option("--months", default=12, show_default=True, help="How many bulletin months to show.")
@click.option("--final", is_flag=True, help="Final Action Dates (when approval can happen) instead of the filing chart.")
def timeline_cmd(question, months: int, final: bool) -> None:  # noqa: ANN001
    """Visa Bulletin history: the filing cutoff month by month.

    For your I-140's category and country, or name one: shield chief timeline EB-3 China
    (--final: the Final Action Dates)"""
    from shield.chief.i485 import timeline_lines

    click.echo("\n".join(timeline_lines(" ".join(question), months=months, final=final or None)))


@chief.command("final-action")
@click.argument("path", type=click.Path(exists=True, dir_okay=False))
@click.option("--month", default="", help="Only if the page doesn't say it, e.g. 'January 2027'.")
def final_action_cmd(path: str, month: str) -> None:
    """Read Final Action Dates from a Visa Bulletin page you saved in Safari.

    travel.state.gov turns away automated requests, so open the month's
    bulletin in Safari, choose File > Save As (Page Source or Web Archive),
    and pass the file here. It's read on this Mac; nothing is sent."""
    from pathlib import Path

    from shield.chief import bulletin
    from shield.chief.kb import get_kb
    from shield.chief.memory import get_memory

    file = Path(path)
    if file.stat().st_size > 5_000_000:
        raise click.ClickException("That file is too large to be a bulletin page.")
    try:
        result = bulletin.import_final(get_memory(), get_kb(), file.read_bytes(), month, file.name)
    except ValueError as exc:
        click.echo("What the file holds (public bulletin text, nothing about you):", err=True)
        for line in bulletin.describe_page(bulletin.saved_page(file.read_bytes())):
            click.echo("  " + line, err=True)
        raise click.ClickException(str(exc)) from exc
    rows = sum(1 for r in result["table"] if bulletin.category_of(r))
    click.echo(f"Final Action Dates for {result['month']}: {rows} employment-based categories read "
               f"({result['added']} new or changed). Where you stand: shield chief i485")


@chief.command("facts")
@click.option("--changes", is_flag=True, help="Only facts a later reading of the source corrected.")
@click.argument("subject", required=False, default="")
def facts_cmd(changes: bool, subject: str) -> None:
    """The dated facts (temporal graph): what is true when, and where it was read.

    shield chief facts "EB-2 India"   ·   shield chief facts --changes"""
    from shield.chief import facts as facts_mod
    from shield.chief.memory import get_memory

    layer = facts_mod.of(get_memory())
    if changes:
        rows = layer.changes()
        if not rows:
            click.echo("No corrections yet: no official source has changed a fact it published.")
        for old, new in rows:
            click.echo(f"{old.invalidated_at[:16]}  {old.subject} · {old.predicate} {old.valid_from[:7]}: "
                       f"{old.object} -> {new.object if new else '?'}")
        return
    if subject:
        for f in layer.history(subject, include_invalid=True):
            mark = "" if f.current else f"   (superseded {f.invalidated_at[:10]})"
            window = f"{f.valid_from} to {f.valid_to}" if f.valid_from else "now"
            click.echo(f"{window:<25} {f.predicate:<18} {f.object}{mark}")
        return
    st = layer.stats()
    click.echo(f"{st['facts']} facts in force, {st['superseded']} superseded (kept as history), from {st['episodes']} readings of official pages.")
    click.echo('Show one: shield chief facts "EB-2 India"; corrections: shield chief facts --changes; history: shield chief timeline')
