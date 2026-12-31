"""Command-line interface for SHIELD (Click-based)."""

from __future__ import annotations

import sys

import click

import shield
from shield.cli.scan_cmd import scan


def _invoked_command(argv: list[str]) -> str:
    """Return the first positional CLI token after global flags."""
    for arg in argv:
        if arg.startswith("-"):
            continue
        return arg
    return ""


# A data-boundary scan must be able to diagnose an invalid SHIELD_HOME.
# Importing the rest of the CLI eagerly would import core.config and resolve that
# path before the scan can turn the failure into a finding.
_DATA_BOUNDARY_BOOTSTRAP = (
    _invoked_command(sys.argv[1:]) == "scan" and "--data-boundaries" in sys.argv[1:]
)


def _should_skip_update_check(ctx: click.Context, argv: list[str]) -> bool:
    """Return true for commands whose diagnostics should remain local-only."""
    if "--research" in argv:
        return True
    return ctx.invoked_subcommand == "scan" and "--data-boundaries" in argv


@click.group(
    help="SHIELD — Smart Hub for Intelligence, Execution, Logistics, and Daily-digest. A private assistant on your Mac.",
    invoke_without_command=True,
)
@click.version_option(version=shield.__version__, prog_name="shield")
@click.option("--verbose", is_flag=True, default=False, help="Enable debug logging")
@click.option("--quiet", is_flag=True, default=False, help="Suppress non-error output")
@click.option(
    "--pick-model",
    "pick_model_bare",
    is_flag=True,
    default=False,
    help=(
        "Bare ``shield``: force interactive model list "
        "(overrides SHIELD_SKIP_MODEL_PICK)."
    ),
)
@click.pass_context
def cli(ctx: click.Context, verbose: bool, quiet: bool, pick_model_bare: bool) -> None:
    """Top-level CLI group."""
    from shield.cli.log_config import setup_logging

    ctx.ensure_object(dict)
    ctx.obj["verbose"] = verbose
    ctx.obj["quiet"] = quiet
    ctx.obj["pick_model_bare"] = pick_model_bare
    # The network gate goes on before anything else can open a connection.
    from shield.security import egress

    egress.install_from_config()
    setup_logging(verbose=verbose, quiet=quiet)

    # Check for updates on interactive commands. The banner is noise in
    # demo recordings of ``shield ask --research``, so skip it whenever
    # the research flag is in argv (cheap argv sniff — Click hasn't
    # parsed the subcommand's args yet at this point). Also skip
    # ``shield scan --data-boundaries`` because it is intended to be a
    # local application-data diagnostic with no outbound calls.
    import sys

    skip_update_check = _should_skip_update_check(ctx, sys.argv[1:])
    if not quiet and ctx.invoked_subcommand and not skip_update_check:
        import threading

        from shield.cli._version_check import check_for_updates

        # Run the PyPI version poll off the hot path: on a cache miss it does
        # a blocking urlopen (up to 3s) that otherwise delays every command,
        # notably `shield serve` startup (#263). It's best-effort and never
        # raises, and the nudge prints to stderr, so a daemon thread is safe —
        # for long-lived commands (serve) it finishes; for short commands that
        # exit first, the check is simply skipped this run (same as a miss).
        threading.Thread(
            target=check_for_updates,
            args=(ctx.invoked_subcommand,),
            daemon=True,
        ).start()

    # First-run guard — routes bare `shield` to chat or init.
    if ctx.invoked_subcommand is None:
        from shield.cli._first_run import check_and_route

        check_and_route(ctx)


cli.add_command(scan, "scan")
if not _DATA_BOUNDARY_BOOTSTRAP:
    from shield.cli._bootstrap import bootstrap_cmd
    from shield.cli.add_cmd import add
    from shield.cli.agent_cmd import agent
    from shield.cli.ask import ask
    from shield.cli.bench_cmd import bench
    from shield.cli.channel_cmd import channel
    from shield.cli.channels_cmd import channels
    from shield.cli.chat_cmd import chat
    from shield.cli.compose_cmd import compose
    from shield.cli.config_cmd import config
    from shield.cli.connect_cmd import connect
    from shield.cli.daemon_cmd import restart, start, status, stop
    from shield.cli.digest_cmd import digest
    from shield.cli.doctor_cmd import doctor
    from shield.cli.eval_cmd import eval_group
    from shield.cli.feedback_cmd import feedback_group
    from shield.cli.gateway_cmd import gateway
    from shield.cli.gui_cmd import gui
    from shield.cli.host_cmd import host
    from shield.cli.init_cmd import init
    from shield.cli.memory_cmd import memory
    from shield.cli.mine_cmd import mine
    from shield.cli.model import model
    from shield.cli.operators_cmd import operators
    from shield.cli.optimize_cmd import optimize_group
    from shield.cli.pearl_cmd import pearl
    from shield.cli.quickstart_cmd import quickstart
    from shield.cli.registry_cmd import registry
    from shield.cli.scheduler_cmd import scheduler
    from shield.cli.self_update_cmd import self_update
    from shield.cli.serve import serve
    from shield.cli.skill_cmd import skill
    from shield.cli.telemetry_cmd import telemetry
    from shield.cli.tool_cmd import tool
    from shield.cli.vault_cmd import vault
    from shield.cli.workflow_cmd import workflow

    cli.add_command(init, "init")
    cli.add_command(ask, "ask")
    cli.add_command(chat, "chat")
    cli.add_command(serve, "serve")
    cli.add_command(model, "model")
    cli.add_command(memory, "memory")
    cli.add_command(mine, "mine")
    cli.add_command(pearl, "pearl")
    cli.add_command(telemetry, "telemetry")
    cli.add_command(bench, "bench")
    cli.add_command(channel, "channel")
    cli.add_command(channels, "channels")
    cli.add_command(scheduler, "scheduler")
    cli.add_command(doctor, "doctor")
    cli.add_command(agent, "agents")
    cli.add_command(workflow, "workflow")
    cli.add_command(skill, "skill")
    cli.add_command(start, "start")
    cli.add_command(stop, "stop")
    cli.add_command(restart, "restart")
    cli.add_command(status, "status")
    cli.add_command(vault, "vault")
    cli.add_command(add, "add")
    cli.add_command(operators, "operators")
    cli.add_command(eval_group, "eval")
    cli.add_command(host, "host")
    cli.add_command(quickstart, "quickstart")
    cli.add_command(optimize_group, "optimize")
    cli.add_command(feedback_group, "feedback")
    cli.add_command(compose, "compose")
    cli.add_command(gateway, "gateway")
    cli.add_command(gui, "gui")
    cli.add_command(tool, "tool")
    cli.add_command(registry, "registry")
    cli.add_command(config, "config")
    cli.add_command(connect, "connect")
    cli.add_command(digest, "digest")

    # Deep Research setup pulls the ingestion pipeline (embeddings/numpy). Guard
    # it so an import-time dependency failure cannot take down the whole CLI.
    try:
        from shield.cli.deep_research_setup_cmd import deep_research_setup

        cli.add_command(deep_research_setup, "deep-research-setup")
        cli.add_command(deep_research_setup, "research")
    except Exception as _dr_exc:
        import logging as _logging

        _logging.getLogger(__name__).debug(
            "deep-research command unavailable: %s", _dr_exc
        )
    cli.add_command(self_update, "self-update")
    cli.add_command(bootstrap_cmd, "_bootstrap")

    # Gateway CLI commands (lazy import to avoid pulling starlette)
    try:
        from shield.cli.auth_cmd import auth

        cli.add_command(auth, "auth")
    except ImportError:
        pass

    try:
        from shield.cli.tunnel_cmd import tunnel

        cli.add_command(tunnel, "tunnel")
    except ImportError:
        pass

    from shield.cli.briefing_cmd import briefing

    cli.add_command(briefing, "briefing")

    from shield.cli.remote_cmd import remote

    cli.add_command(remote, "remote")

    from shield.cli.mail_cmd import mail

    cli.add_command(mail, "mail")

    from shield.cli.calendar_cmd import calendar

    cli.add_command(calendar, "calendar")

    from shield.cli.voice_cmd import voice

    cli.add_command(voice, "voice")

    from shield.cli.actions_cmd import actions

    cli.add_command(actions, "actions")

    from shield.cli.memories_cmd import memories

    cli.add_command(memories, "memories")

    from shield.cli.lists_cmd import lists
    from shield.cli.notes_cmd import notes

    cli.add_command(lists, "lists")
    from shield.cli.notify_cmd import notify

    cli.add_command(notify, "notify")
    from shield.cli.egress_cmd import egress as egress_group

    cli.add_command(egress_group, "egress")
    from shield.cli.router_cmd import router as router_group

    cli.add_command(router_group, "router")
    from shield.cli.about_cmd import about

    cli.add_command(about, "about")
    from shield.cli.records_cmd import records

    cli.add_command(records, "records")
    from shield.cli.chief_cmd import chief

    cli.add_command(chief, "chief")
    from shield.cli.plan_cmd import plan

    cli.add_command(plan, "plan")
    from shield.cli.trip_cmd import trip

    cli.add_command(trip, "trip")
    from shield.cli.keys_cmd import backup_cmd, keys, restore_cmd_top

    cli.add_command(keys, "keys")
    cli.add_command(backup_cmd, "backup")
    cli.add_command(restore_cmd_top, "restore")
    from shield.cli.workload_cmd import workload

    cli.add_command(workload, "workload")

    cli.add_command(notes, "notes")

    from shield.cli.autostart_cmd import autostart, health

    cli.add_command(autostart, "autostart")
    cli.add_command(health, "health")


def main() -> None:
    """Entry point registered as ``shield`` console script."""
    import sys

    if sys.platform == "win32":
        for _stream in (sys.stdout, sys.stderr):
            if hasattr(_stream, "reconfigure"):
                try:
                    _stream.reconfigure(encoding="utf-8", errors="replace")
                except (AttributeError, OSError):
                    pass
    try:
        cli()
    except ValueError as exc:
        # A broken config.toml: say where and how to fix it, no traceback.
        # (Looked up lazily: importing the config module here would change
        # when other startup errors are reported.)
        config_module = sys.modules.get("shield.core.config")
        error_type = getattr(config_module, "ConfigFileError", None)
        if error_type is None or not isinstance(exc, error_type):
            raise
        print(f"\n{exc}\n", file=sys.stderr)
        raise SystemExit(2) from None


__all__ = ["cli", "main"]
