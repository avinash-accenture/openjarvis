# ruff: noqa: E501
"""``shield router``: how SHIELD routes requests, and where time goes."""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict

import click


@click.group("router")
def router() -> None:
    """The request router: explain one request, or summarise the trace."""


@router.command("explain")
@click.argument("text", nargs=-1, required=True)
def explain(text: tuple) -> None:
    """Which intent and tier a request gets (nothing is carried out)."""
    from shield.ontology.live import refresh
    from shield.router import classify

    refresh(force=True, notify=False)  # route with the current about-me.toml
    route = classify(" ".join(text))
    info = route.info
    tier = {0: "0 (plain code, no model)", 1: "1 (one narrow model call)",
            2: "2 (the full local assistant)"}[info.tier]
    click.echo(f"Intent:  {route.intent}  ({info.description})")
    click.echo(f"Tier:    {tier}")
    if info.approval:
        click.echo("Changes: something outside SHIELD; waits for your approval")
    elif info.writes:
        click.echo("Changes: SHIELD's own data (lists, notes or memory)")
    if info.network:
        click.echo(f"Network: {info.network} (see shield egress status)")
    for key, value in route.slots.items():
        click.echo(f"  {key}: {value}")
    if route.reason:
        click.echo(f"Why:     {route.reason}")
    _explain_about(" ".join(text))
    from shield.core.code_version import stale_server

    stale = stale_server()
    if stale:
        click.echo(f"\nNote:    this is what the code on disk does. {stale}")


def _explain_about(question: str) -> None:
    """What the about-me store (checked before the calendar and the model)
    made of the question: who it recognised, and its answer if it had one."""
    try:
        from shield.ontology.answers import answer
        from shield.ontology.importer import about_path
        from shield.ontology.live import read_state, refresh
        from shield.ontology.store import get_store
        from shield.tools.personal_data import today_local

        status = refresh(force=True, notify=False)
        store = get_store()
        if status == "missing":
            click.echo(f"About-me: no {about_path()} (start with: shield about init)")
            return
        if status == "error":
            errors = read_state().get("errors", [])
            what = "nothing is loaded" if not store.entities() else "the previous version is in use"
            click.echo(f"About-me: {about_path().name} has a mistake, so {what}:")
            for error in errors[:3]:
                click.echo(f"          - {error}")
            click.echo("          details: shield about check")
            if not store.entities():
                return
        elif not store.entities():
            click.echo("About-me: empty (the file has no people or places yet)")
            return
        names = [e.name for e in store.mentioned(question)]
        click.echo(f"About-me: checked first; recognised: {', '.join(names) if names else 'no one by name'}")
        from shield.ontology import changes

        change = changes.parse(question, today_local(), store)
        if change is not None:
            if change.block:
                click.echo(f"          a change, proposed for your approval: {change.description}")
                for line in change.block.splitlines():
                    click.echo(f"            {line}")
            else:
                click.echo(f"          a change it won't guess: {change.reply}")
            return
        from shield.ontology import sources
        from shield.ontology.store import citing

        with citing() as used:
            found = answer(question, today_local(), store)
        if found is None:
            click.echo("          no answer there, so it went on to the next step")
        else:
            click.echo("          answered it:")
            for line in found.text.splitlines():
                click.echo(f"          {line}")
            cited = sources.lines(used)
            if cited:
                click.echo("          from about-me.toml:")
                for line in cited:
                    click.echo(f"            {line}")
    except Exception as exc:  # noqa: BLE001
        click.echo(f"About-me: couldn't check ({exc})")


@router.command("stats")
@click.option("--last", default=500, show_default=True, help="Requests to include.")
def stats(last: int) -> None:
    """Requests by intent and tier, with median times."""
    from shield.router import trace

    entries = trace.read(last)
    if not entries:
        click.echo("No requests traced yet.")
        return
    tiers = Counter(e.get("tier") for e in entries)
    total = len(entries)
    click.echo(f"{total} requests")
    for tier, label in ((0, "plain code"), (2, "model"), (None, "not answered")):
        if tiers.get(tier):
            click.echo(f"  tier {tier if tier is not None else '-'} {label:<13} {tiers[tier]:>5}  ({100 * tiers[tier] / total:.0f}%)")
    times = defaultdict(list)
    for e in entries:
        times[(e.get("intent") or "?", e.get("tier"))].append(float(e.get("ms") or 0))
    click.echo("\nIntent                  tier  count  median    p90")
    for (intent, tier), values in sorted(times.items(), key=lambda kv: -len(kv[1])):
        values.sort()
        p90 = values[min(len(values) - 1, int(0.9 * len(values)))]
        click.echo(
            f"  {intent:<22} {tier if tier is not None else '-':>3}  {len(values):>5}"
            f"  {statistics.median(values) / 1000:>5.1f}s {p90 / 1000:>5.1f}s"
        )


_SHOW_NAMES = click.option("--show-names", is_flag=True,
                           help="Show real names and private values (masked by default, so it's safe to paste).")


def _masker(show_names: bool):  # noqa: ANN202
    """Masks the names and private values the about-me store knows."""
    if show_names:
        return lambda text: text
    try:
        from shield.ontology.labels import mask
        from shield.ontology.live import refresh
        from shield.ontology.store import get_store

        refresh(notify=False)
        store = get_store()
        if not store.entities():
            return lambda text: text
    except Exception:  # noqa: BLE001
        return lambda text: text

    def masked(text: str) -> str:
        found = mask(text, store, purpose="export")
        return found.text + (" [has health/contact/finance details]" if found.blocked or any(
            store.vocab.labels.get(n, {}).get("cloud") == "never" for n in found.labels) else "")

    return masked


def _masked_note(show_names: bool) -> None:
    if not show_names:
        click.echo("(Names and private values from about-me.toml are masked, e.g. [person 1]; others, like "
                   "email senders, aren't known to SHIELD, so check before pasting. --show-names to see them.)")


@router.command("recent")
@click.option("-n", "limit", default=10, show_default=True)
@_SHOW_NAMES
def recent(limit: int, show_names: bool) -> None:
    """The last requests and what answered each (about-me, calendar, model...)."""
    from shield.router import trace

    found = trace.read(2000)[-limit:]
    if not found:
        click.echo("No requests traced yet.")
        return
    hide = _masker(show_names)
    for e in found:
        text = hide(e.get("text") or "") or "(text not recorded)"
        click.echo(f"{e.get('ts', '')[:16]}  {e.get('intent', ''):<16} {e.get('answered_by', ''):<22} {text}")
    _masked_note(show_names)


@router.command("misses")
@click.option("-n", "limit", default=20, show_default=True)
@_SHOW_NAMES
def misses(limit: int, show_names: bool) -> None:
    """Recent requests that went to the model or weren't answered: candidates
    for new intents."""
    from shield.router import trace

    found = [e for e in trace.read(2000) if e.get("tier") != 0][-limit:]
    if not found:
        click.echo("Every traced request was answered without the model.")
        return
    hide = _masker(show_names)
    for e in found:
        text = hide(e.get("text") or "") or "(text not recorded)"
        click.echo(
            f"{e.get('ts', '')[:16]}  {e.get('intent', ''):<16} "
            f"{float(e.get('ms') or 0) / 1000:>5.1f}s  {text}"
        )
    _masked_note(show_names)
