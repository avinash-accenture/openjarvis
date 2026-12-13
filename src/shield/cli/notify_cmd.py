"""``shield notify``: notifications on your devices."""

from __future__ import annotations

import click
from rich.console import Console
from rich.markup import escape


@click.group("notify", invoke_without_command=True)
@click.pass_context
def notify(ctx) -> None:
    """Notifications for approvals and the morning briefing."""
    if ctx.invoked_subcommand is None:
        ctx.invoke(status_cmd)


@notify.command("status")
def status_cmd() -> None:
    """Which devices get notifications."""
    from shield.core.config import load_config
    from shield.push import devices

    console = Console()
    cfg = load_config().notifications
    found = devices.devices()
    if not found:
        console.print(
            "No device has notifications on. Turn them on in SHIELD › Settings "
            "› Notifications (on iPhone: in the Home Screen app)."
        )
    for d in found:
        shown = devices.public(d)
        err = shown["last_error"]
        tail = f"  [red]last error: {escape(err)}[/red]" if err else ""
        sent = shown["last_sent"] or "never"
        console.print(
            f"[bold]{escape(shown['name'])}[/bold]  {shown['service']}  "
            f"last sent: {sent}  [dim]{shown['id']}[/dim]{tail}"
        )
    console.print(
        f"Approvals: {'on' if cfg.approvals else 'off'}   "
        f"Briefing: {'on' if cfg.briefing else 'off'}   "
        f"Details on lock screen: {'on' if cfg.details else 'off'}"
        + ("" if cfg.enabled else "   [yellow](all notifications off)[/yellow]")
    )


@notify.command("test")
def test_cmd() -> None:
    """Send a test notification to every device."""
    from shield.push.notify import send_all

    message = {"title": "SHIELD", "body": "Test from your Mac.", "url": "/settings"}
    results = send_all({**message, "tag": "test"})
    if not results:
        raise click.ClickException("No device has notifications on.")
    for r in results:
        state = "sent" if r["ok"] else f"failed: {r['error']}"
        Console().print(f"{escape(r['name'])}: {escape(state)}")


@notify.command("off")
@click.argument("device", required=False)
def off_cmd(device: str | None) -> None:
    """Stop notifications to one device (id from status), or to all."""
    from shield.push import devices

    if device:
        if not devices.remove(device):
            raise click.ClickException("No such device.")
        click.echo("Removed.")
    else:
        click.echo(f"Removed {devices.remove_all()} device(s).")
