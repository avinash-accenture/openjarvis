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
