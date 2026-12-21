# ruff: noqa: E501
"""``shield autostart`` and ``shield health``: keep everything running.

Starts at login and restarts after a crash, using macOS LaunchAgents (no
administrator rights, nothing runs as root):

* Ollama: ``ollama serve`` on 127.0.0.1 only, restarted if it stops.
* SHIELD server: ``shield serve``, waits for Ollama at login.
* Morning briefing: 9:10 daily, plus a catch-up at login before noon.
* Tailscale: added to Login Items; its Serve setting survives restarts.

LaunchAgents start when you log in. After a restart with FileVault on (the
macOS default), they start once you log in; see ``docs/personal/autostart.md``.
"""

from __future__ import annotations

import json
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

import click
from rich.console import Console
from rich.markup import escape

OLLAMA_LABEL = "com.shield.ollama"
_OLLAMA_CANDIDATES = (
    "/Applications/Ollama.app/Contents/Resources/ollama",
    "/opt/homebrew/bin/ollama",
    "/usr/local/bin/ollama",
)
_TAILSCALE_APP = "/Applications/Tailscale.app"


def _agents_dir() -> Path:
    return Path.home() / "Library" / "LaunchAgents"


def ollama_plist_path() -> Path:
    return _agents_dir() / f"{OLLAMA_LABEL}.plist"


def ollama_binary() -> Optional[str]:
    found = shutil.which("ollama")
    if found:
        return found
    for candidate in _OLLAMA_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


def build_ollama_plist(*, ollama_path: str, log_dir: str, keep_alive: str) -> bytes:
    environment = {
        # Loopback only: nothing else on the network can reach the model.
        "OLLAMA_HOST": "127.0.0.1:11434",
        # One request at a time keeps Ollama's reuse of the shared prompt
        # (SHIELD's rules) in a single slot, which is much faster on a CPU.
        "OLLAMA_NUM_PARALLEL": "1",
        # The main model and an optional quick model can both stay loaded.
        "OLLAMA_MAX_LOADED_MODELS": "2",
    }
    if keep_alive:
        environment["OLLAMA_KEEP_ALIVE"] = keep_alive
    return plistlib.dumps(
        {
            "Label": OLLAMA_LABEL,
            "ProgramArguments": [ollama_path, "serve"],
            "RunAtLoad": True,
            "KeepAlive": True,
            "ThrottleInterval": 10,
            "ProcessType": "Interactive",
            "EnvironmentVariables": environment,
            "StandardOutPath": str(Path(log_dir) / "ollama.log"),
            "StandardErrorPath": str(Path(log_dir) / "ollama.log"),
        }
    )


def _launchctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True, check=False)


def _load(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _launchctl("unload", str(path))
    path.write_bytes(data)
    done = _launchctl("load", "-w", str(path))
    if done.returncode != 0:
        raise click.ClickException(f"launchctl load {path.name} failed: {done.stderr.strip()}")


def _osascript(script: str, timeout: float = 20) -> Tuple[int, str]:
    try:
        done = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return done.returncode, (done.stdout or done.stderr).strip()


def login_items() -> Optional[List[str]]:
    code, out = _osascript('tell application "System Events" to get the name of every login item')
    if code != 0:
        return None
    return [item.strip() for item in out.split(",") if item.strip()]


@click.group("autostart")
def autostart() -> None:
    """Start Ollama, SHIELD, Tailscale and the briefing at login."""


@autostart.command("install")
@click.option("--no-tailscale", is_flag=True, help="Leave Tailscale's login item alone.")
def install(no_tailscale: bool) -> None:
    """Set everything to start at login and restart if it stops."""
    from shield.cli.briefing_cmd import install_schedule
    from shield.cli.remote_cmd import install_server
    from shield.core.config import load_config
    from shield.core.paths import get_config_dir

    if sys.platform != "darwin":
        raise click.ClickException("Autostart uses macOS LaunchAgents.")
    console = Console()
    log_dir = get_config_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    # 1. Ollama
    binary = ollama_binary()
    if binary is None:
        raise click.ClickException(
            "Ollama isn't installed. Install it from ollama.com (or `brew install "
            "ollama`), then run this again."
        )
    keep_alive = str(load_config().engine.ollama.keep_alive or "")
    _load(ollama_plist_path(), build_ollama_plist(ollama_path=binary, log_dir=str(log_dir), keep_alive=keep_alive))
    console.print(f"[green]✓[/green] Ollama starts at login and restarts if it stops ({escape(binary)}).")
    items = login_items() or []
    if any(item.lower() == "ollama" for item in items):
        console.print(
            "  [yellow]The Ollama app is also in Login Items.[/yellow] Remove it (System "
            "Settings > General > Login Items) so only one copy runs; SHIELD's copy "
            "now handles it."
        )

    # 2. SHIELD server and 3. the briefing
    ctx = click.get_current_context()
    ctx.invoke(install_server)
    console.print("[green]✓[/green] SHIELD server starts at login, waits for Ollama, restarts if it stops.")
    ctx.invoke(install_schedule, at="")
    console.print("[green]✓[/green] Morning briefing scheduled, with a catch-up at login.")

    # 4. Mail: SHIELD reads what the Mail app downloads, so keep it open.
    if any(item.lower() == "mail" for item in items):
        console.print("[green]✓[/green] Mail is already in Login Items.")
    else:
        code, out = _osascript(
            'tell application "System Events" to make login item at end with '
            'properties {path:"/System/Applications/Mail.app", hidden:true}'
        )
        if code == 0:
            console.print("[green]✓[/green] Mail opens (hidden) at login, so new mail keeps arriving.")
        else:
            console.print(
                "[yellow]![/yellow] Couldn't add Mail to Login Items. Add it in System "
                "Settings > General > Login Items; SHIELD only sees mail Mail has downloaded."
            )

    # 5. Tailscale
    if not no_tailscale:
        if not Path(_TAILSCALE_APP).exists():
            console.print("[yellow]![/yellow] Tailscale isn't installed in /Applications; skipped.")
        elif any(item.lower() == "tailscale" for item in items):
            console.print("[green]✓[/green] Tailscale is already in Login Items.")
        else:
            code, out = _osascript(
                'tell application "System Events" to make login item at end with '
                f'properties {{path:"{_TAILSCALE_APP}", hidden:true}}'
            )
            if code == 0:
                console.print("[green]✓[/green] Tailscale added to Login Items.")
            else:
                console.print(
                    "[yellow]![/yellow] Couldn't add Tailscale to Login Items "
                    f"({escape(out[:120])}). Add it in System Settings > General > Login Items."
                )
        console.print("  Tailscale Serve (your iPhone address) is kept by Tailscale across restarts.")

    console.print(
        "\nDesktop Macs only (a MacBook rides out power cuts on battery): to "
        "start again by itself after a power cut:\n"
        "  sudo pmset -a autorestart 1\n"
        "Check everything with: shield health"
    )


@autostart.command("uninstall")
def uninstall() -> None:
    """Stop starting Ollama, SHIELD and the briefing at login."""
    from shield.cli.briefing_cmd import uninstall_schedule
    from shield.cli.remote_cmd import uninstall_server

    path = ollama_plist_path()
    if path.exists():
        _launchctl("unload", "-w", str(path))
        path.unlink()
        click.echo(f"Removed {path}")
    ctx = click.get_current_context()
    ctx.invoke(uninstall_server)
    ctx.invoke(uninstall_schedule)
    click.echo("Tailscale's login item was left as it is.")


def _http_ok(url: str, headers: Optional[dict] = None) -> bool:
    import httpx

    try:
        return httpx.get(url, headers=headers or {}, timeout=3).status_code < 500
    except httpx.HTTPError:
        return False


@click.command("health")
def health() -> None:
    """Is everything running? Ollama, server, Tailscale, schedules, inbox."""
    from shield.cli.briefing_cmd import LABEL as BRIEFING_LABEL
    from shield.cli.briefing_cmd import read_status
    from shield.cli.remote_cmd import SERVER_LABEL, tailscale_binary
    from shield.core.config import load_config

    console = Console()
    config = load_config()
    ok = "[green]✓[/green]"
    bad = "[red]✗[/red]"
    warn = "[yellow]![/yellow]"
    mac = sys.platform == "darwin"

    def loaded(label: str) -> Optional[bool]:
        return _launchctl("list", label).returncode == 0 if mac else None

    def line(state: Optional[bool], text: str) -> None:
        mark = ok if state else (warn if state is None else bad)
        console.print(f"{mark} {text}")

    host = config.engine.ollama_host or "http://127.0.0.1:11434"
    line(_http_ok(f"{host}/api/version"), f"Ollama answering at {host}")
    line(loaded(OLLAMA_LABEL), "Ollama starts at login (shield autostart install)")

    port = config.server.port
    line(_http_ok(f"http://127.0.0.1:{port}/health"), f"SHIELD server answering on 127.0.0.1:{port}")
    line(loaded(SERVER_LABEL), "SHIELD server starts at login")
    from shield.core.code_version import stale_server

    stale = stale_server()
    if stale:
        line(False, stale)

    binary = tailscale_binary()
    running = None
    if binary:
        try:
            done = subprocess.run([binary, "status", "--json"], capture_output=True, text=True, timeout=10, check=False)
            running = json.loads(done.stdout or "{}").get("BackendState") == "Running"
        except (OSError, ValueError, subprocess.TimeoutExpired):
            running = False
    line(running, "Tailscale connected" if binary else "Tailscale not found")

    gate = str(getattr(config.security, "egress", "enforce") or "enforce").lower()
    line(
        gate == "enforce" or (None if gate == "log" else False),
        {
            "enforce": "Network gate on: nothing leaves except allowed destinations",
            "log": "Network gate only logging (security.egress = log)",
        }.get(gate, "Network gate OFF: shield config set security.egress enforce"),
    )

    try:
        from shield.connectors import apple_mail

        conn = apple_mail._open_mail_db()
        if conn is not None:
            try:
                mail_time = apple_mail.MailTime.detect(conn)
            finally:
                conn.close()
            if mail_time.newest:
                import time as _time

                hours = (_time.time() - mail_time.to_unix(mail_time.newest)) / 3600
                line(
                    hours < 6,
                    f"Mail downloading (newest message {hours:.0f} h ago)"
                    + ("" if hours < 6 else ": open Mail and take accounts online"),
                )
    except Exception:  # noqa: BLE001
        pass
    line(loaded(BRIEFING_LABEL), "Morning briefing scheduled")
    last = read_status()
    if last:
        result = "OK" if last.get("ok") else "FAILED: " + "; ".join(last.get("problems") or [])
        console.print(f"  Last briefing: {escape(str(last.get('finished') or last.get('started')))} {escape(result)}")

    try:
        from shield.actions.store import get_store as actions_store

        waiting = len(actions_store().list(["pending", "failed"]))
        console.print(f"{ok if not waiting else warn} Actions waiting for approval: {waiting}")
    except Exception:  # noqa: BLE001
        pass
    try:
        from shield.personal_memory import get_store as memory_store

        store = memory_store()
        suggested = len(store.list("suggested"))
        console.print(f"{ok} Memories: {len(store.list('active'))} kept, {suggested} suggested")
    except Exception:  # noqa: BLE001
        pass

    if mac:
        from shield.core.workload import read_heat, settings

        heat = read_heat()
        cfg = settings()
        held = (cfg.pause_when_hot and heat.hot) or (cfg.pause_on_battery and heat.on_battery)
        console.print(
            f"{warn if held else ok} Heat: {escape(heat.describe())}"
            + (" (background work waits)" if held else "")
        )
        try:
            pm = subprocess.run(["pmset", "-g"], capture_output=True, text=True, timeout=5, check=False).stdout
            values = [line_.split() for line_ in pm.splitlines()]
            setting = next((v[1] for v in values if len(v) > 1 and v[0] == "autorestart"), None)
            if setting is None:
                # MacBooks don't offer it: the battery rides out a power cut.
                console.print(f"{ok} Power cuts: not needed on a MacBook (it runs on battery)")
            else:
                line(setting == "1", "Restart after a power cut (sudo pmset -a autorestart 1)")
        except (OSError, subprocess.TimeoutExpired):
            pass
