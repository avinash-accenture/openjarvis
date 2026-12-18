"""``shield egress``: what SHIELD may send off this Mac, and what it did."""

from __future__ import annotations

import click


@click.group("egress")
def egress() -> None:
    """The network gate: allowed destinations and the log of what left."""


@egress.command("status")
def status() -> None:
    """Show the gate's mode and the allowed internet destinations."""
    from shield.core.config import load_config
    from shield.security import egress as gate

    security = load_config().security
    configured = str(getattr(security, "egress", "enforce") or "enforce").lower()
    extra = gate._as_list(getattr(security, "egress_allow", []))
    running = gate.mode()
    click.echo(f"Network gate: {configured} (this command: {running})")
    if configured == "off":
        click.echo(
            "  ! The gate is off: SHIELD processes can reach any host. Turn it on:\n"
            "    shield config set security.egress enforce"
        )
    elif configured == "log":
        click.echo("  Only recording: hosts that aren't allowed are still reached.")
    click.echo("\nAlways allowed: this Mac, your local network, your tailnet.")
    click.echo("Allowed on the internet:")
    for name, (why, hosts) in gate.DESTINATIONS.items():
        click.echo(f"  {name:<14} {', '.join(hosts)}")
        click.echo(f"  {'':<14} {why}")
    for host in extra:
        click.echo(f"  {'you allowed':<14} {host}")
    blocked = [e for e in gate.read_log(500) if e.get("outcome") != "sent"]
    sent = [e for e in gate.read_log(500) if e.get("outcome") == "sent"]
    click.echo(
        f"\nRecent log: {len(sent)} request(s) left the Mac, "
        f"{len(blocked)} blocked (shield egress log)."
    )


@egress.command("log")
@click.option("-n", "limit", default=30, show_default=True)
@click.option("--blocked", is_flag=True, help="Only what was blocked.")
def log(limit: int, blocked: bool) -> None:
    """What SHIELD sent off this Mac (or tried to), newest last."""
    from shield.security import egress as gate

    entries = gate.read_log(limit, blocked_only=blocked)
    if not entries:
        click.echo("Nothing blocked yet." if blocked else "Nothing in the log yet.")
        return
    for e in entries:
        what = e.get("purpose") or e.get("destination") or ""
        click.echo(
            f"{e.get('ts', '')[:19]}  {e.get('outcome', ''):<11} {e.get('host', '')}"
            f"{'  - ' + what if what else ''}  [{e.get('process', '')}]"
        )


@egress.command("check")
@click.argument("host")
def check(host: str) -> None:
    """Would SHIELD be allowed to reach HOST?"""
    from urllib.parse import urlsplit

    from shield.core.config import load_config
    from shield.security import egress as gate

    name = urlsplit(host).hostname if "://" in host else host
    extra = gate._as_list(getattr(load_config().security, "egress_allow", []))
    decision = gate.decide(name, extra)
    verdict = "allowed" if decision.allowed else "blocked"
    click.echo(f"{name}: {verdict} ({decision.reason})")
    if not decision.allowed:
        click.echo(
            "To allow it (it will be logged each time):\n"
            f'  shield config set security.egress_allow \'["{name}"]\''
        )
