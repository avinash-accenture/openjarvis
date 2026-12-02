# ruff: noqa: E501
"""Reading sent mail, and mail from a named account."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from shield.agents.addressing import strip_address
from shield.agents.fast_path import answer, mentioned_account
from shield.connectors import apple_mail
from shield.connectors.apple_mail_accounts import MailAccount
from tests.tools.test_personal_data import TODAY, _emlx


@pytest.fixture
def named(mailbox, monkeypatch):
    """The fixture's accounts, named as in `shield mail name`, plus a Gmail
    message you sent (kept in All Mail, as Gmail does) with a recipient."""
    monkeypatch.setattr(
        apple_mail,
        "_ACCOUNTS",
        (
            ("Home iCloud", "icloud-id", "imap://icloud/INBOX"),
            MailAccount(
                name="Avi Gmail",
                account_id="gmail-id",
                inbox_url="imap://gmail/INBOX",
                gmail=True,
                all_mail_mailbox=50,
                exclude_label=72,
            ),
            ("Work", "outlook-id", "ews://outlook/Inbox"),
        ),
    )
    monkeypatch.setattr(apple_mail, "_own_addresses", lambda: {"me@icloud.test", "avi@gmail.test"})
    db = mailbox / "Envelope Index"
    conn = sqlite3.connect(db)
    sent_at = (datetime.now(timezone.utc) - timedelta(minutes=30)).timestamp()
    conn.executescript(
        """
        CREATE TABLE recipients (ROWID INTEGER PRIMARY KEY, message INTEGER, address INTEGER, type INTEGER);
        INSERT INTO subjects VALUES (90, 'Saturday dinner');
        INSERT INTO addresses VALUES (90, 'Avi <avi@gmail.test>');
        INSERT INTO addresses VALUES (91, 'Priya Raman <priya@gmail.test>');
        INSERT INTO recipients VALUES (1, 120, 91, 0);
        """
    )
    conn.execute(
        "INSERT INTO messages VALUES (120, NULL, ?, 1, 0, 8, 90, 90, 50, 0, '')", (sent_at,)
    )
    conn.commit()
    conn.close()
    body = (
        "Hi Priya, yes, 7 works for me. I'll book the table at Luigi's.\n\n"
        "On Tue, Priya Raman wrote: Are you free Saturday at 7?"
    )
    _emlx(mailbox / "Mail" / "gmail-id" / "[Gmail].mbox" / "All Mail.mbox" / "x" / "Data" / "Messages" / "120.emlx",
          "Saturday dinner", "avi@gmail.test", body)
    return mailbox


def test_account_named_in_speech(named) -> None:
    assert mentioned_account("read my last sent email from Avi Gmail account") == "Avi Gmail"
    assert mentioned_account("anything new in Avi's G-mail?") == "Avi Gmail"  # as Whisper writes it
    assert mentioned_account("latest email in my work account") == "Work"
    assert mentioned_account("email about work stuff") is None


def test_read_last_sent_email_from_an_account(named) -> None:
    said = "Hey Sam, read my last sent email from Avi Gmail account"
    result = answer(strip_address(said), today=TODAY)
    assert result.intent == "mail" and result.sources == ["m120"]
    assert result.text.startswith('Your last sent email from Avi Gmail [m120]: "Saturday dinner", to Priya Raman,')
    assert "It says: Hi Priya, yes, 7 works for me. I'll book the table at Luigi's." in result.text
    assert "Are you free" not in result.text  # the quoted earlier message is left out


def test_last_sent_email_to_someone_any_account(named) -> None:
    result = answer("what was the last email I sent to Priya?", today=TODAY)
    assert result.sources == ["m120"]


def test_sent_folder_of_another_account(named) -> None:
    result = answer("read my last sent email from my Home iCloud account", today=TODAY)
    assert result.sources == ["m106"]
    assert '"Sent insurance note"' in result.text and "It says: sent mail" in result.text


def test_nothing_sent(named) -> None:
    text = answer("read my last sent email to Walgreens", today=TODAY).text
    assert text == "I found no email you sent to walgreens in the last year."


def test_latest_received_in_an_account(named) -> None:
    summarize = MagicMock(return_value="Priya asks if you're free Saturday at 7.")
    result = answer("what's my latest email in Avi Gmail?", today=TODAY, summarize=summarize)
    assert result.sources == ["m103"]  # the sent one isn't "received"
    assert "Summary: Priya asks" in result.text


def test_read_means_read_it_all_without_the_model(named) -> None:
    summarize = MagicMock()
    result = answer("Read my latest email from Allstate", today=TODAY, summarize=summarize)
    assert "It says: Your auto policy renews on January 3, 2027. Premium $812." in result.text
    summarize.assert_not_called()


def test_unread_in_an_account(named) -> None:
    result = answer("any unread emails in my Work account?", today=TODAY)
    assert result.sources == ["m109"]
    assert " in Work" in result.text


def test_model_tools_find_and_open_sent_mail(named) -> None:
    from shield.tools.personal_data import GetEmailTool, SearchEmailTool

    found = SearchEmailTool().execute(sent=True, account="Avi Gmail").content
    assert found.startswith("[m120]") and "To: Priya Raman" in found
    opened = GetEmailTool().execute(message_id="m106")
    assert opened.success and "Sent insurance note" in opened.content
