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
