"""Discover Apple Mail accounts from the local Mail database.

Nothing about a particular Mac is hard-coded: the Mail data folder (V9, V10,
...), the account ids (UUIDs), each account's Inbox mailbox, and Gmail's
"All Mail" mailbox are all read from Mail's own ``Envelope Index``. Display
names come from macOS's account list (``~/Library/Accounts/Accounts4.sqlite``)
when it can be read, else from ``[mail] account_names``, else a generic name.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import unquote, urlsplit

_ACCOUNTS_DB = Path.home() / "Library" / "Accounts" / "Accounts4.sqlite"
_INBOX_NAMES = {"inbox"}
_ALL_MAIL = re.compile(r"\[gmail\]/all mail$|\[google mail\]/all mail$", re.I)


@dataclass(frozen=True)
class MailAccount:
    """One Mail account and how to select its Inbox messages."""

    name: str
    account_id: str
    inbox_url: str
    gmail: bool = False
    # Gmail keeps messages in "All Mail" and marks Inbox membership by label.
    all_mail_mailbox: Optional[int] = None
    inbox_label: Optional[int] = None
    exclude_label: Optional[int] = None

    def __iter__(self):  # (name, id, url) like the old tuples
        return iter((self.name, self.account_id, self.inbox_url))


def newest_mail_dir(library: Optional[Path] = None) -> Optional[Path]:
    """The highest ``~/Library/Mail/V<n>`` that has an Envelope Index."""
    library = library or (Path.home() / "Library" / "Mail")
    candidates = []
    for path in library.glob("V*"):
        match = re.fullmatch(r"V(\d+)", path.name)
        if match and (path / "MailData" / "Envelope Index").is_file():
            candidates.append((int(match.group(1)), path))
    return max(candidates)[1] if candidates else None


def _split(url: str) -> tuple[str, str]:
    """(account id, decoded mailbox path) from a mailbox URL."""
    parts = urlsplit(url or "")
    return parts.netloc, unquote(parts.path.lstrip("/"))


def _account_rows(path: Path = _ACCOUNTS_DB) -> Dict[str, tuple]:
    """Account id -> (description, username), using the parent account's
    values when the Mail account's own record has none.

    The name you type in "Description" usually lives on the parent (the
    Internet Account); Mail's folder id is the child (IMAP/EWS) record.
    """
    try:
        uri = path.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=2)
    except (sqlite3.Error, OSError):
        return {}
    try:
        try:
            rows = conn.execute(
                "SELECT c.ZIDENTIFIER, c.ZACCOUNTDESCRIPTION, c.ZUSERNAME, "
                "p.ZACCOUNTDESCRIPTION, p.ZUSERNAME FROM ZACCOUNT c "
                "LEFT JOIN ZACCOUNT p ON p.Z_PK = c.ZPARENTACCOUNT"
            ).fetchall()
        except sqlite3.Error:
            rows = [
                (i, d, u, None, None)
                for i, d, u in conn.execute(
                    "SELECT ZIDENTIFIER, ZACCOUNTDESCRIPTION, ZUSERNAME FROM ZACCOUNT"
                ).fetchall()
            ]
    except sqlite3.Error:
        return {}
    finally:
        conn.close()
    result: Dict[str, tuple] = {}
    for identifier, description, username, parent_description, parent_username in rows:
        if identifier:
            result[str(identifier)] = (
                str(description or parent_description or ""),
                str(username or parent_username or ""),
            )
    return result


def account_display_names(path: Path = _ACCOUNTS_DB) -> Dict[str, str]:
    """Account id -> description from macOS's account list, if readable."""
    names: Dict[str, str] = {}
    for identifier, (description, username) in _account_rows(path).items():
        if description or username:
            names[identifier] = description or username
    return names


def account_address_hint(conn: sqlite3.Connection, mailbox_ids: List[int]) -> str:
    """The address an account's mail is most often sent to (its own address),
    from recent messages: tells apart accounts with the same name."""
    if not mailbox_ids:
        return ""
    marks = ",".join("?" * len(mailbox_ids))
    try:
        row = conn.execute(
            "SELECT a.address, COUNT(*) AS n FROM recipients r "
            "JOIN addresses a ON a.ROWID = r.address "
            "JOIN messages m ON m.ROWID = r.message "
            f"WHERE m.mailbox IN ({marks}) AND r.type = 0 "
            "GROUP BY a.address ORDER BY n DESC LIMIT 1",
            mailbox_ids,
        ).fetchone()
    except sqlite3.Error:
        return ""
    return str(row[0]) if row and row[0] else ""


def discover_accounts(
    conn: sqlite3.Connection,
    *,
    names: Optional[Dict[str, str]] = None,
    exclude: Iterable[str] = (),
    gmail_mode: str = "auto",
    gmail_exclude_label: int = 0,
) -> List[MailAccount]:
    """Accounts that have an Inbox mailbox, in a stable order."""
    names = dict(names or {})
    excluded = {e.strip().casefold() for e in exclude if e and e.strip()}
    rows = conn.execute("SELECT ROWID, url FROM mailboxes").fetchall()

    inboxes: Dict[str, tuple[int, str]] = {}
    all_mail: Dict[str, int] = {}
    for rowid, url in rows:
        account_id, mailbox = _split(str(url or ""))
        if not account_id:
            continue
        if mailbox.casefold() in _INBOX_NAMES:
            inboxes.setdefault(account_id, (int(rowid), str(url)))
        elif _ALL_MAIL.search(mailbox):
            all_mail[account_id] = int(rowid)

    accounts: List[MailAccount] = []
    unnamed = 0
    for account_id in sorted(inboxes):
        inbox_rowid, inbox_url = inboxes[account_id]
        gmail = account_id in all_mail
        name = names.get(account_id)
        if not name and gmail:
            name = "Gmail"
        if (name or "").casefold() in excluded or account_id.casefold() in excluded:
            continue
        if not name:
            unnamed += 1
            name = f"Mail account {unnamed}"
        inbox_label = exclude_label = None
        if gmail:
            if gmail_mode in ("auto", "inbox_label"):
                inbox_label = inbox_rowid
            elif gmail_mode == "exclude_label" and gmail_exclude_label:
                exclude_label = int(gmail_exclude_label)
        accounts.append(
            MailAccount(
                name=name,
                account_id=account_id,
                inbox_url=inbox_url,
                gmail=gmail,
                all_mail_mailbox=all_mail.get(account_id),
                inbox_label=inbox_label,
                exclude_label=exclude_label,
            )
        )
    # Distinct names, so citations and filters stay unambiguous.
    seen: Dict[str, int] = {}
    result = []
    for account in accounts:
        count = seen.get(account.name, 0) + 1
        seen[account.name] = count
        if count > 1:
            renamed = {**account.__dict__, "name": f"{account.name} {count}"}
            account = MailAccount(**renamed)
        result.append(account)
    return result


def gmail_inbox_sql(account: MailAccount) -> tuple[str, list[Any]]:
    """SQL condition (and params) selecting a Gmail account's Inbox mail."""
    sql = "m.mailbox = ?"
    params: list[Any] = [account.all_mail_mailbox]
    label_exists = (
        "EXISTS (SELECT 1 FROM server_messages sm JOIN server_labels sl "
        "ON sl.server_message = sm.ROWID WHERE sm.message = m.ROWID "
        "AND sl.label = ?)"
    )
    if account.inbox_label is not None:
        sql += " AND " + label_exists
        params.append(account.inbox_label)
    elif account.exclude_label is not None:
        sql += " AND NOT " + label_exists
        params.append(account.exclude_label)
    return sql, params


#: Folders whose mail didn't "arrive" for you: what you sent or wrote, and
#: what Mail or the server set aside as junk or deleted.
_NOT_RECEIVED = re.compile(
    r"^(sent|sent items|sent messages|sent mail|drafts|trash|deleted items|"
    r"deleted messages|bin|junk|junk e-?mail|spam|bulk mail|outbox)$",
    re.IGNORECASE,
)


def own_addresses(path: Path = _ACCOUNTS_DB) -> set:
    """Your own email addresses (from macOS's account list), lower-case."""
    try:
        uri = path.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=2)
    except (sqlite3.Error, OSError):
        return set()
    try:
        rows = conn.execute("SELECT ZUSERNAME FROM ZACCOUNT").fetchall()
    except sqlite3.Error:
        return set()
    finally:
        conn.close()
    return {str(r[0]).strip().lower() for r in rows if r[0] and "@" in str(r[0])}


def received_mailbox_ids(conn: sqlite3.Connection, account: "MailAccount") -> List[int]:
    """Every folder of *account* that holds mail you received (Inbox,
    archives, your own folders), leaving out Sent, Drafts, Junk and Trash."""
    from urllib.parse import unquote

    prefix = account.inbox_url.rsplit("/", 1)[0] + "/"
    ids = []
    for row_id, url in conn.execute("SELECT ROWID, url FROM mailboxes"):
        url = str(url or "")
        if not url.startswith(prefix):
            continue
        name = unquote(url.rstrip("/").rsplit("/", 1)[-1])
        if not _NOT_RECEIVED.match(name.strip()):
            ids.append(int(row_id))
    return ids


def account_usernames(path: Path = _ACCOUNTS_DB) -> Dict[str, str]:
    """Account id -> its sign-in address (to tell similar accounts apart)."""
    return {i: u for i, (_, u) in _account_rows(path).items() if u}
