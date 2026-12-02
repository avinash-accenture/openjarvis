# ruff: noqa: E501
"""The briefing reads all received mail, read or unread, not just the Inbox."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import pytest

import shield.connectors.apple_mail as apple_mail
from tests.connectors.test_apple_mail import _configure_connector, _make_mail_db

NOW = datetime(2026, 12, 2, 12, tzinfo=timezone.utc).timestamp()


def _mail(tmp_path, monkeypatch):
    db_path = tmp_path / "mail.sqlite"
    conn = _make_mail_db(db_path)
    conn.executescript(
        """
        INSERT INTO mailboxes VALUES (2, 'imap://test-account/Archive');
        INSERT INTO mailboxes VALUES (3, 'imap://test-account/Sent%20Messages');
        INSERT INTO mailboxes VALUES (4, 'imap://test-account/Junk');
        INSERT INTO mailboxes VALUES (5, 'imap://test-account/Receipts');
        INSERT INTO mailboxes VALUES (6, 'imap://other-account/INBOX');
        INSERT INTO addresses VALUES (2, 'me@example.test');
        INSERT INTO subjects VALUES (2, 'Read and archived');
        INSERT INTO subjects VALUES (3, 'Something I sent');
        INSERT INTO subjects VALUES (4, 'Junk');
        INSERT INTO subjects VALUES (5, 'Receipt filed by a rule');
        INSERT INTO subjects VALUES (6, 'Other account');
        INSERT INTO subjects VALUES (7, 'My own reply sitting in Inbox');
        """
    )
    rows = [
        # rowid, read, subject, sender, mailbox
        (1, 1, 1, 1, 1),  # Inbox, already read
        (2, 1, 2, 1, 2),  # Archive, read
        (3, 1, 3, 2, 3),  # Sent: not received
        (4, 0, 4, 1, 4),  # Junk: not wanted
        (5, 0, 5, 1, 5),  # your own folder
        (6, 0, 6, 1, 6),  # another account's Inbox (not this account)
        (7, 1, 7, 2, 1),  # from me, in Inbox (threaded copy)
        (8, 1, 1, 1, 2),  # an old message, outside the window
    ]
    for rowid, read, subject, sender, mailbox in rows:
        when = NOW - (40 * 3600 if rowid == 8 else 3600)
        conn.execute(
            "INSERT INTO messages VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, 0)",
            (rowid, when, when, read, rowid, subject, sender, mailbox),
        )
    conn.commit()
    conn.close()
    root = tmp_path / "Mail"
    (root / "synthetic-account").mkdir(parents=True)
    _configure_connector(monkeypatch, db_path, root)
    monkeypatch.setattr(apple_mail, "_own_addresses", lambda: {"me@example.test"})


def _subjects(scope, monkeypatch):
    monkeypatch.setattr(apple_mail, "briefing_scope", lambda: scope)
    docs = list(
        apple_mail.AppleMailConnector().sync(
            since=datetime.fromtimestamp(NOW - 24 * 3600, timezone.utc)
        )
    )
    return sorted(d.title for d in docs), docs


def test_received_scope_includes_read_archived_and_filed_mail(tmp_path, monkeypatch) -> None:
    _mail(tmp_path, monkeypatch)
    titles, docs = _subjects("received", monkeypatch)
    assert titles == ["Read and archived", "Receipt filed by a rule", "Synthetic message"]
    read_flags = {d.title: d.metadata["unread"] for d in docs}
    assert read_flags["Synthetic message"] is False  # read mail is included


def test_inbox_scope_keeps_the_old_behaviour(tmp_path, monkeypatch) -> None:
    _mail(tmp_path, monkeypatch)
    titles, _ = _subjects("inbox", monkeypatch)
    assert titles == ["My own reply sitting in Inbox", "Synthetic message"]


def test_received_mailboxes_skip_sent_drafts_junk_trash(tmp_path) -> None:
    from shield.connectors.apple_mail_accounts import MailAccount, received_mailbox_ids

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE mailboxes (ROWID INTEGER PRIMARY KEY, url TEXT)")
    names = ["INBOX", "Archive", "Sent", "Sent%20Items", "Drafts", "Deleted%20Items", "Trash", "Junk%20E-mail", "Spam", "Projects%2FWork", "Presentations"]
    for i, name in enumerate(names, start=1):
        conn.execute("INSERT INTO mailboxes VALUES (?, ?)", (i, f"ews://acct/{name}"))
    account = MailAccount(name="Work", account_id="acct", inbox_url="ews://acct/INBOX")
    kept = {names[i - 1] for i in received_mailbox_ids(conn, account)}
    assert kept == {"INBOX", "Archive", "Projects%2FWork", "Presentations"}


def test_default_scope_is_received() -> None:
    from shield.core.config import ShieldConfig

    assert ShieldConfig().mail.briefing_scope == "received"


@pytest.mark.parametrize("value", ["received", "inbox", "bogus"])
def test_scope_setting_is_read(monkeypatch, value) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(apple_mail, "_mail_config", lambda: SimpleNamespace(briefing_scope=value))
    assert apple_mail.briefing_scope() == ("received" if value == "bogus" else value)


def test_dates_counted_from_2001_are_understood(tmp_path, monkeypatch) -> None:
    """Some Mail databases count seconds from 2001; mail must not look 31 years old."""
    _mail(tmp_path, monkeypatch)
    db = tmp_path / "mail.sqlite"
    conn = sqlite3.connect(db)
    conn.execute(
        "UPDATE messages SET date_received = date_received - 978307200, "
        "date_sent = date_sent - 978307200"
    )
    conn.commit()
    conn.close()
    titles, docs = _subjects("received", monkeypatch)
    assert titles == ["Read and archived", "Receipt filed by a rule", "Synthetic message"]
    assert abs(docs[0].timestamp.timestamp() - (NOW - 3600)) < 1


@pytest.mark.parametrize(
    ("newest", "scale", "offset"),
    [(1.76e9, 1.0, 0.0), (7.86e8, 1.0, 978307200.0), (1.76e12, 1000.0, 0.0)],
)
def test_time_base_detection(newest, scale, offset) -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE messages (date_received REAL, date_sent REAL)")
    conn.execute("INSERT INTO messages VALUES (?, ?)", (newest, newest))
    detected = apple_mail.MailTime.detect(conn)
    assert (detected.scale, detected.offset) == (scale, offset)
    assert abs(detected.to_unix(detected.to_db(1.76e9)) - 1.76e9) < 1e-3
