# ruff: noqa: E501
"""``shield mail doctor``: show what the local Apple Mail reader can see."""

from __future__ import annotations

import sqlite3
import time

import click


@click.group("mail")
def mail() -> None:
    """Local Apple Mail access."""


@mail.command("doctor")
@click.option("--days", default=7, show_default=True, help="Window for counts.")
def doctor(days: int) -> None:
    """Show the Mail folder, discovered accounts and recent message counts."""
    from shield.connectors import apple_mail
    from shield.connectors.apple_mail_accounts import gmail_inbox_sql

    root = apple_mail.mail_root()
    db = apple_mail.mail_db()
    click.echo(f"Mail folder: {root or 'NOT FOUND'}")
    click.echo(f"Database:    {db or 'NOT FOUND'}")
    if db is None or not db.is_file():
        click.echo(
            "\nCannot read Apple Mail. Open Mail once, and give the app running "
            "this command Full Disk Access (System Settings > Privacy & "
            "Security > Full Disk Access)."
        )
        raise SystemExit(1)

    accounts = apple_mail.accounts()
    from shield.connectors.apple_mail_accounts import (
        account_address_hint,
        account_usernames,
        received_mailbox_ids,
    )

    addresses = account_usernames()
    if not accounts:
        click.echo("\nNo accounts with an Inbox were found.")
        raise SystemExit(1)

    conn = apple_mail._open_mail_db()
    if conn is None:
        click.echo("\nThe database exists but could not be opened (permissions?).")
        raise SystemExit(1)
    mail_time = apple_mail.MailTime.detect(conn)
    since = mail_time.to_db(time.time() - days * 86400)
    try:
        total = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        newest = (
            time.strftime("%Y-%m-%d %H:%M", time.localtime(mail_time.to_unix(mail_time.newest)))
            if mail_time.newest
            else "none"
        )
        click.echo(
            f"Messages:    {total} in total; newest {newest} "
            f"(raw {mail_time.newest}, read as {mail_time.describe()})"
        )
        if mail_time.newest and time.time() - mail_time.to_unix(mail_time.newest) > 6 * 3600:
            click.echo(
                "  ! Mail hasn't stored anything new for over 6 hours. SHIELD reads "
                "what the Mail app downloads: open Mail, make sure your accounts are "
                "online (Mailbox > Take All Accounts Online) and keep Mail running "
                "(shield autostart install keeps it open in the background)."
            )
        scope = apple_mail.briefing_scope()
        click.echo(
            f"\nAccounts (messages in the last {days} days). The briefing reads "
            + (
                "all received mail, read or unread (not Sent, Drafts, Junk, Trash)."
                if scope == "received"
                else "the Inbox only ([mail] briefing_scope = \"inbox\")."
            )
        )
        for account in accounts:
            if not addresses.get(account.account_id):
                boxes = (
                    [account.all_mail_mailbox]
                    if account.gmail and account.all_mail_mailbox
                    else received_mailbox_ids(conn, account)
                )
                hint = account_address_hint(conn, boxes)
                if hint:
                    addresses[account.account_id] = f"(mail to {hint})"
            if account.gmail:
                sql, params = gmail_inbox_sql(account)
                inbox = _count(conn, sql, params, since)
                everything = _count(
                    conn, "m.mailbox = ?", [account.all_mail_mailbox], since
                )
                unread = _count_or_none(
                    conn, "m.mailbox = ? AND m.read = 0", [account.all_mail_mailbox], since
                )
                click.echo(
                    f"  {account.name:<20} Gmail  {addresses.get(account.account_id, '')}  id={account.account_id}\n"
                    f"      Inbox (by label): {inbox}   All Mail: {everything} "
                    f"({unread} unread; includes mail you sent)"
                )
                for label, n, url in _labels(conn, account.all_mail_mailbox, since):
                    click.echo(f"        label {label:>6}: {n:>5}  {url}")
            else:
                from shield.connectors.apple_mail_accounts import received_mailbox_ids

                n = _count(conn, "b.url = ?", [account.inbox_url], since)
                ids = received_mailbox_ids(conn, account) or [-1]
                marks = ",".join("?" * len(ids))
                received = _count(conn, f"m.mailbox IN ({marks})", ids, since)
                unread = _count_or_none(conn, f"m.mailbox IN ({marks}) AND m.read = 0", ids, since)
                click.echo(
                    f"  {account.name:<20} {account.inbox_url.split(':', 1)[0]:<6} "
                    f"{addresses.get(account.account_id, '')}  "
                    f"id={account.account_id}\n      Inbox: {n}   "
                    f"All received: {received} ({unread} unread)"
                )
    finally:
        conn.close()
    click.echo(
        "\nThese names are spoken in the briefing. Give an account a better one:\n"
        '  shield mail name "Gmail 2" "Personal Gmail"\n'
        "(the current name or the start of the id both work)."
    )


def _count(conn: sqlite3.Connection, condition: str, params: list, since: float) -> int:
    row = conn.execute(
        "SELECT COUNT(*) FROM messages m JOIN mailboxes b ON b.ROWID = m.mailbox "
        f"WHERE {condition} AND m.deleted = 0 "
        "AND COALESCE(m.date_received, m.date_sent) >= ?",
        [*params, since],
    ).fetchone()
    return int(row[0] if row else 0)


def _count_or_none(conn: sqlite3.Connection, condition: str, params: list, since: float):
    try:
        return _count(conn, condition, params, since)
    except sqlite3.Error:
        return "?"


def _labels(conn: sqlite3.Connection, mailbox: int, since: float) -> list:
    """Server labels on recent All Mail messages, with the mailbox they name."""
    try:
        return conn.execute(
            "SELECT sl.label, COUNT(*), COALESCE(b.url, '') FROM messages m "
            "JOIN server_messages sm ON sm.message = m.ROWID "
            "JOIN server_labels sl ON sl.server_message = sm.ROWID "
            "LEFT JOIN mailboxes b ON b.ROWID = sl.label "
            "WHERE m.mailbox = ? AND m.deleted = 0 AND m.date_received >= ? "
            "GROUP BY sl.label ORDER BY COUNT(*) DESC LIMIT 8",
            [mailbox, since],
        ).fetchall()
    except sqlite3.Error:
        return []


@mail.command("name")
@click.argument("account")
@click.argument("new_name")
def name_cmd(account: str, new_name: str) -> None:
    """Give an account the name SHIELD uses (and speaks), e.g.
    shield mail name "Gmail 2" "Personal Gmail"."""
    import tomlkit

    from shield.connectors import apple_mail
    from shield.core.config import get_config_path, load_config

    new_name = " ".join(new_name.split())
    if not new_name or len(new_name) > 40:
        raise click.ClickException("Use a short name (up to 40 characters).")
    wanted = account.strip().lower()
    matches = [
        a
        for a in apple_mail.accounts()
        if a.name.lower() == wanted or a.account_id.lower().startswith(wanted)
    ]
    if len(matches) != 1:
        names = ", ".join(f'"{a.name}"' for a in apple_mail.accounts())
        raise click.ClickException(
            f"{'No' if not matches else 'More than one'} account matches {account!r}. "
            f"Use one of: {names}, or the start of its id from shield mail doctor."
        )
    target = matches[0]
    path = get_config_path()
    doc = tomlkit.parse(path.read_text(encoding="utf-8")) if path.exists() else tomlkit.document()
    mail_section = doc.setdefault("mail", tomlkit.table())
    names_table = mail_section.setdefault("account_names", tomlkit.table())
    names_table[target.account_id] = new_name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tomlkit.dumps(doc), encoding="utf-8")
    load_config.cache_clear()
    click.echo(f'"{target.name}" is now "{new_name}". Restart the server to use it: shield remote install-server')
