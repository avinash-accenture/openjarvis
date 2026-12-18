"""``shield workload``: your requests first, background work when it's cool."""

from __future__ import annotations

import click
from rich.console import Console
from rich.markup import escape


@click.group("workload")
def workload() -> None:
    """Background model work waits for you, heat and battery."""


@workload.command("status")
def status() -> None:
    """Heat, power, and whether background work would wait now."""
    from shield.core import workload as wl

    console = Console()
    cfg = wl.settings()
    heat = wl.read_heat(max_age=0)
    console.print(f"Mac: {escape(heat.describe())}")
    busy = wl.interactive_busy()
    console.print(f"Requests in progress: {busy}")
    reasons = wl.reasons_to_wait(cfg=cfg, heat=heat)
    if reasons:
        console.print("Background work would wait: " + escape("; ".join(reasons)))
    else:
        console.print("Background work would run now.")
    console.print(
        f"Settings: pause when hot {'on' if cfg.pause_when_hot else 'off'}, "
        f"on battery {'on' if cfg.pause_on_battery else 'off'}, "
        f"at most {cfg.max_wait_minutes:g} min per job"
    )


@workload.command("log")
@click.option("-n", "limit", default=20, show_default=True, help="How many entries.")
def log(limit: int) -> None:
    """When background work waited, for how long and why."""
    from shield.core import workload as wl

    console = Console()
    entries = wl.read_log(limit)
    if not entries:
        console.print("Background work hasn't had to wait yet.")
        return
    for entry in entries:
        console.print(
            f"{escape(str(entry.get('ts', '')))}  {escape(str(entry.get('job', '')))}: "
            f"waited {entry.get('waited_s', 0):.0f}s, "
            + escape("; ".join(entry.get("because") or []))
        )
