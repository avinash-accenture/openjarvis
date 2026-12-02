# ruff: noqa: E501
"""Apple Mail account discovery (no per-Mac values in code)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from click.testing import CliRunner

import shield.connectors.apple_mail as apple_mail
from shield.connectors.apple_mail_accounts import (
    MailAccount,
    discover_accounts,
    gmail_inbox_sql,
    newest_mail_dir,
)

ICLOUD = "11111111-AAAA-4AAA-8AAA-111111111111"
GMAIL = "22222222-BBBB-4BBB-8BBB-222222222222"
YAHOO1 = "33333333-CCCC-4CCC-8CCC-333333333333"
YAHOO2 = "44444444-DDDD-4DDD-8DDD-444444444444"
OUTLOOK = "55555555-EEEE-4EEE-8EEE-555555555555"


def _db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.executescript(
        f"""
        CREATE TABLE mailboxes (ROWID INTEGER PRIMARY KEY, url TEXT);
        INSERT INTO mailboxes VALUES (1, 'imap://{ICLOUD}/INBOX');
        INSERT INTO mailboxes VALUES (2, 'imap://{ICLOUD}/Sent%20Messages');
        INSERT INTO mailboxes VALUES (10, 'imap://{GMAIL}/INBOX');
        INSERT INTO mailboxes VALUES (11, 'imap://{GMAIL}/%5BGmail%5D/All%20Mail');
        INSERT INTO mailboxes VALUES (20, 'imap://{YAHOO1}/Inbox');
        INSERT INTO mailboxes VALUES (30, 'imap://{YAHOO2}/INBOX');
        INSERT INTO mailboxes VALUES (40, 'ews://{OUTLOOK}/Inbox');
        INSERT INTO mailboxes VALUES (50, 'local://none/Drafts');
        """
    )
    return conn


def test_discovers_every_account_with_an_inbox(tmp_path) -> None:
    conn = _db(tmp_path / "Envelope Index")
    names = {ICLOUD: "iCloud", YAHOO1: "Yahoo", YAHOO2: "Yahoo", OUTLOOK: "Outlook"}
    accounts = discover_accounts(conn, names=names)
    by_id = {a.account_id: a for a in accounts}
    assert set(by_id) == {ICLOUD, GMAIL, YAHOO1, YAHOO2, OUTLOOK}
    assert by_id[ICLOUD].inbox_url == f"imap://{ICLOUD}/INBOX"
    assert by_id[OUTLOOK].inbox_url == f"ews://{OUTLOOK}/Inbox"
    gmail = by_id[GMAIL]
    assert gmail.gmail and gmail.name == "Gmail"
    assert gmail.all_mail_mailbox == 11 and gmail.inbox_label == 10
    # Duplicate display names are made distinct.
    assert sorted(a.name for a in accounts if a.name.startswith("Yahoo")) == [
        "Yahoo",
        "Yahoo 2",
    ]


def test_unnamed_accounts_get_generic_names_and_exclusions_apply(tmp_path) -> None:
    conn = _db(tmp_path / "Envelope Index")
    accounts = discover_accounts(conn, exclude=["Gmail", OUTLOOK])
    names = sorted(a.name for a in accounts)
    assert names == ["Mail account 1", "Mail account 2", "Mail account 3"]


@pytest.mark.parametrize(
    ("mode", "label", "inbox", "exclude"),
    [
        ("auto", 0, 10, None),
        ("inbox_label", 0, 10, None),
        ("exclude_label", 72, None, 72),
        ("all_mail", 0, None, None),
    ],
)
def test_gmail_modes(tmp_path, mode, label, inbox, exclude) -> None:
    conn = _db(tmp_path / "Envelope Index")
    gmail = next(
        a
        for a in discover_accounts(conn, gmail_mode=mode, gmail_exclude_label=label)
        if a.gmail
    )
    assert (gmail.inbox_label, gmail.exclude_label) == (inbox, exclude)
    sql, params = gmail_inbox_sql(gmail)
    assert params[0] == 11
    assert ("NOT EXISTS" in sql) == (exclude is not None)


def test_newest_mail_dir_picks_highest_version(tmp_path) -> None:
    for version in ("V9", "V10", "V11"):
        (tmp_path / version / "MailData").mkdir(parents=True)
    (tmp_path / "V9" / "MailData" / "Envelope Index").write_text("")
    (tmp_path / "V10" / "MailData" / "Envelope Index").write_text("")
    # V11 has no database yet, so it is skipped.
    assert newest_mail_dir(tmp_path) == tmp_path / "V10"
    assert newest_mail_dir(tmp_path / "missing") is None


def test_account_unpacks_like_the_old_tuples() -> None:
    account = MailAccount(name="iCloud", account_id="x", inbox_url="imap://x/INBOX")
    name, account_id, url = account
    assert (name, account_id, url) == ("iCloud", "x", "imap://x/INBOX")


def test_no_personal_account_ids_in_code() -> None:
    source = Path(apple_mail.__file__).read_text()
    assert apple_mail._ACCOUNTS == ()
    for leaked in ("0215DEC8", "8F4B893C", "7E7AA7B5", "B5548858", "9F267112"):
        assert leaked not in source


def test_connector_uses_discovered_accounts(tmp_path, monkeypatch) -> None:
    db = tmp_path / "Envelope Index"
    _db(db).close()
    monkeypatch.setattr(apple_mail, "_MAIL_DB", db)
    monkeypatch.setattr(apple_mail, "_MAIL_ROOT", tmp_path)
    monkeypatch.setattr(apple_mail, "account_display_names", lambda: {ICLOUD: "iCloud"})
    names = {a.name for a in apple_mail.accounts()}
    assert "iCloud" in names and "Gmail" in names


def test_mail_doctor_reports_accounts(tmp_path, monkeypatch) -> None:
    from shield.cli.mail_cmd import mail

    db = tmp_path / "Envelope Index"
    conn = _db(db)
    conn.executescript(
        """
        CREATE TABLE messages (ROWID INTEGER PRIMARY KEY, date_received REAL,
            date_sent REAL, mailbox INTEGER, deleted INTEGER);
        CREATE TABLE server_messages (ROWID INTEGER PRIMARY KEY, message INTEGER);
        CREATE TABLE server_labels (server_message INTEGER, label INTEGER);
        INSERT INTO messages VALUES (1, strftime('%s','now'), NULL, 1, 0);
        INSERT INTO messages VALUES (2, strftime('%s','now'), NULL, 11, 0);
        INSERT INTO server_messages VALUES (1, 2);
        INSERT INTO server_labels VALUES (1, 10);
        """
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(apple_mail, "_MAIL_DB", db)
    monkeypatch.setattr(apple_mail, "_MAIL_ROOT", tmp_path)
    monkeypatch.setattr(apple_mail, "account_display_names", lambda: {ICLOUD: "iCloud"})
    result = CliRunner().invoke(mail, ["doctor"])
    assert result.exit_code == 0, result.output
    assert "iCloud" in result.output and "Inbox: 1" in result.output
    assert "Inbox (by label): 1   All Mail: 1" in result.output
    assert f"imap://{GMAIL}/INBOX" in result.output  # label 10 resolved to a mailbox


def test_mail_name_saves_a_spoken_name(monkeypatch) -> None:
    from click.testing import CliRunner

    from shield.cli.mail_cmd import mail
    from shield.connectors import apple_mail
    from shield.connectors.apple_mail_accounts import MailAccount
    from shield.core.config import get_config_path, load_config

    accounts = [
        MailAccount(name="Gmail", account_id="08566F59-1AC8", inbox_url="imap://a/INBOX", gmail=True),
        MailAccount(name="Gmail 2", account_id="4655EC78-05D9", inbox_url="imap://b/INBOX", gmail=True),
    ]
    monkeypatch.setattr(apple_mail, "accounts", lambda: accounts)
    runner = CliRunner()
    done = runner.invoke(mail, ["name", "Gmail 2", "Personal Gmail"])
    assert done.exit_code == 0, done.output
    assert runner.invoke(mail, ["name", "08566f59", "Work Gmail"]).exit_code == 0
    load_config.cache_clear()
    names = load_config(get_config_path()).mail.account_names
    assert names == {"4655EC78-05D9": "Personal Gmail", "08566F59-1AC8": "Work Gmail"}
    assert runner.invoke(mail, ["name", "Yahoo", "x"]).exit_code != 0
    load_config.cache_clear()


def test_names_come_from_the_parent_account(tmp_path) -> None:
    """The Description you type lives on the parent account record."""
    from shield.connectors.apple_mail_accounts import account_display_names, account_usernames

    db = tmp_path / "Accounts4.sqlite"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE ZACCOUNT (Z_PK INTEGER PRIMARY KEY, ZIDENTIFIER TEXT, "
        "ZACCOUNTDESCRIPTION TEXT, ZUSERNAME TEXT, ZPARENTACCOUNT INTEGER)"
    )
    conn.executemany(
        "INSERT INTO ZACCOUNT VALUES (?, ?, ?, ?, ?)",
        [
            (1, "PARENT-1", "Personal Gmail", "avi@gmail.example", None),
            (2, "4655EC78", None, None, 1),  # Mail's folder id: the child
            (3, "9F267112", "Avi Outlook", "avi@outlook.example", None),
        ],
    )
    conn.commit()
    conn.close()
    assert account_display_names(db)["4655EC78"] == "Personal Gmail"
    assert account_usernames(db)["4655EC78"] == "avi@gmail.example"
    assert account_display_names(db)["9F267112"] == "Avi Outlook"


def test_address_hint_from_recipients() -> None:
    from shield.connectors.apple_mail_accounts import account_address_hint

    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE messages (ROWID INTEGER PRIMARY KEY, mailbox INTEGER);
        CREATE TABLE addresses (ROWID INTEGER PRIMARY KEY, address TEXT);
        CREATE TABLE recipients (ROWID INTEGER PRIMARY KEY, message INTEGER, address INTEGER, type INTEGER);
        INSERT INTO addresses VALUES (1, 'me@yahoo.example'), (2, 'friend@x.example');
        INSERT INTO messages VALUES (1, 7), (2, 7), (3, 7), (4, 8);
        INSERT INTO recipients VALUES (1, 1, 1, 0), (2, 2, 1, 0), (3, 3, 2, 0), (4, 3, 1, 1), (5, 4, 2, 0);
        """
    )
    assert account_address_hint(conn, [7]) == "me@yahoo.example"
    assert account_address_hint(conn, []) == ""
