# ruff: noqa: E501
"""``shield keys``, ``shield backup``, ``shield restore``."""

from __future__ import annotations

from pathlib import Path

import click


@click.group()
def keys() -> None:
    """The master key that encrypts records, about-me and backups, and its recovery code."""


@keys.command("status")
def status_cmd() -> None:
    """Where this device keeps the key, and its fingerprint (the same on every device that has it)."""
    from shield.security import master_key

    if not master_key.exists():
        click.echo("No master key on this device yet. It's made the first time something is encrypted, "
                   "or restore yours: shield keys restore")
        return
    click.echo(f"Key: {master_key.location()}")
    click.echo(f"Fingerprint: {master_key.fingerprint()}")


@keys.command("recovery")
def recovery_cmd() -> None:
    """Show the recovery code: write it down or put it in a password manager."""
    from shield.security import master_key

    click.echo("The recovery code opens everything SHIELD encrypts (records, about-me, backups) on any device.\n"
               "Keep it on paper or in a password manager. Don't put it in a note, an email, a chat or a photo.")
    if not click.confirm("Show it now?", default=False):
        return
    click.echo("")
    click.echo("  " + master_key.recovery_code(master_key.get()))
    click.echo(f"\nFingerprint: {master_key.fingerprint()}. Clear the screen when you're done (Cmd-K in Terminal).")


@keys.command("check")
def check_cmd() -> None:
    """Check that a recovery code (the one you saved) matches this device's key. Changes nothing."""
    from shield.security import master_key

    if not master_key.exists():
        raise click.ClickException("No key on this device to compare with.")
    code = click.prompt("Recovery code (14 groups of 4)", hide_input=True)
    try:
        key = master_key.parse_recovery_code(code)
    except ValueError as exc:
        raise click.ClickException(str(exc))
    if key == master_key.get(create=False):
        click.echo(f"Matches: this code restores this device's key ({master_key.fingerprint()}).")
    else:
        raise click.ClickException(f"Doesn't match. That code is for key {master_key.fingerprint(key)}; "
                                   f"this device has {master_key.fingerprint()}. Save the right one: shield keys recovery")


@keys.command("restore")
@click.option("--replace", is_flag=True, help="Replace a different key already on this device.")
def restore_cmd(replace: bool) -> None:
    """Put the key back on this device from its recovery code (new or repaired machine)."""
    from shield.security import master_key

    code = click.prompt("Recovery code (14 groups of 4)", hide_input=True)
    try:
        key = master_key.restore(code, replace=replace)
    except (ValueError, master_key.KeyError_) as exc:
        raise click.ClickException(str(exc))
    click.echo(f"Restored: {master_key.location()}, fingerprint {master_key.fingerprint(key)}.")


@click.command("backup")
@click.argument("dest", type=click.Path(path_type=Path))
@click.option("--verify", "verify_only", is_flag=True,
              help="Don't make a backup: open DEST (a .shieldbak file) and check it, changing nothing.")
def backup_cmd(dest: Path, verify_only: bool) -> None:
    """Write one encrypted backup of everything SHIELD keeps about you to DEST
    (a folder, e.g. an external drive, or a file name). With --verify, check a
    backup instead."""
    from shield.security import backup, master_key

    if verify_only:
        _verify(dest)
        return
    try:
        done = backup.create(dest)
    except backup.BackupError as exc:
        raise click.ClickException(str(exc))
    click.echo(f"Backup: {done['path']} ({done['files']} files, {done['bytes'] / 1e6:.1f} MB, key {done['key']}).")
    for item in done["skipped"]:
        click.echo(f"  left out: {item}")
    click.echo("It opens only with this key; your recovery code restores the key anywhere."
               + ("" if master_key.exists() else ""))


def _verify(path: Path) -> None:
    from shield.security import backup

    if path.is_dir():
        found = sorted(path.glob("*.shieldbak"))
        if not found:
            raise click.ClickException(f"No .shieldbak files in {path}.")
        path = found[-1]
    try:
        report = backup.verify(path)
    except backup.BackupError as exc:
        raise click.ClickException(str(exc))
    click.echo(f"{path.name}: made {report['created']}, key {report['key']}")
    click.echo(f"  decrypted and checked {report['files']} files ({report['databases']} databases)")
    click.echo(f"  about-me: {report['about_me']}")
    click.echo(f"  records:  {report['records']}")
    if report["problems"]:
        for problem in report["problems"]:
            click.echo(f"  PROBLEM: {problem}")
        raise click.ClickException("This backup has problems; make a new one.")
    click.echo("  OK: this backup restores with this key. Nothing was changed.")


@click.command("restore")
@click.argument("src", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--yes", is_flag=True, help="Don't ask.")
def restore_cmd_top(src: Path, yes: bool) -> None:
    """Restore a backup made with shield backup. The current SHIELD folder is
    moved aside (not deleted). Stop the server first."""
    from shield.core.paths import get_config_dir
    from shield.security import backup, master_key

    if not master_key.exists():
        click.echo("This device has no key yet. Enter your recovery code to restore it.")
        code = click.prompt("Recovery code (14 groups of 4)", hide_input=True)
        try:
            master_key.restore(code)
        except (ValueError, master_key.KeyError_) as exc:
            raise click.ClickException(str(exc))
    try:
        manifest = backup.inspect(src)
    except backup.BackupError as exc:
        raise click.ClickException(str(exc))
    click.echo(f"Backup from {manifest.get('created')} ({manifest.get('host_os')}), {len(manifest.get('files', []))} files.")
    home = get_config_dir()
    if _server_running():
        raise click.ClickException("SHIELD's server is running. Stop it first "
                                   "(macOS: launchctl bootout gui/$(id -u)/com.shield.server), then run this again.")
    if not yes and not click.confirm(f"Replace {home} with it? (the current one is kept as {home.name}.before-restore-…)", default=False):
        return
    try:
        done = backup.restore(src)
    except backup.BackupError as exc:
        raise click.ClickException(str(exc))
    click.echo(f"Restored {done['files']} files.")
    for aside in done["moved_aside"]:
        click.echo(f"  previous copy kept at {aside}")
    click.echo("Start SHIELD again (macOS: shield autostart install, or shield serve).")


def _server_running() -> bool:
    import socket

    try:
        from shield.core.config import load_config

        port = int(getattr(load_config().server, "port", 8000) or 8000)
    except Exception:  # noqa: BLE001
        port = 8000
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0
