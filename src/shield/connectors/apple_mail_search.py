# ruff: noqa: E501
"""Read-only search over the local Apple Mail database.

Covers the same mailboxes as the morning briefing: each configured account's
Inbox, plus Gmail's All Mail minus messages labelled as not in the Inbox.
Nothing is ever written to Mail's database (it is opened read-only).

Messages are identified by ``m<ROWID>`` (the Envelope Index row id), which is
unique across all accounts and short enough for a small model to cite.
"""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr
from pathlib import Path
from typing import Any, Dict, List, Optional

from shield.connectors import apple_mail as _mail
from shield.connectors.apple_mail_accounts import gmail_inbox_sql

MAX_LIMIT = 25
BODY_SCAN_LIMIT = 300  # most recent messages read when searching bodies
_ID = re.compile(r"^m(\d+)$")


@dataclass
class MailRef:
    message_id: str
    account: str
    sender: str
    subject: str
    received: datetime
    unread: bool
    flagged: bool
    conversation_id: str
    row_id: int
    body: Optional[str] = None
    body_available: bool = False
    headers: Dict[str, object] = field(default_factory=dict)
    recipients: List[str] = field(default_factory=list)
    sender_name: str = ""  # the display name ("Lincoln Elementary via ParentSquare")


def parse_message_id(message_id: str) -> Optional[int]:
    match = _ID.match(str(message_id).strip())
    return int(match.group(1)) if match else None


def _scope() -> tuple[str, list]:
    """SQL fragment limiting rows to each account's mail.

    Ordinary accounts: their Inbox. Gmail: all of "All Mail" (so archived
    mail is searchable too), unless an exclusion label is configured.
    """
    clauses = []
    params: list = []
    for account in _mail.accounts():
        if account.gmail and account.all_mail_mailbox is not None:
            if account.exclude_label is not None:
                sql, extra = gmail_inbox_sql(account)
            else:
                sql, extra = "m.mailbox = ?", [account.all_mail_mailbox]
            clauses.append(f"({sql})")
            params += extra
        else:
            clauses.append("b.url = ?")
            params.append(account.inbox_url)
    if not clauses:
        return "0", []
    return "(" + " OR ".join(clauses) + ")", params


_SELECT = """
SELECT
    m.ROWID AS row_id,
    m.date_received AS date_received,
    m.date_sent AS date_sent,
    m.read AS is_read,
    m.flagged AS is_flagged,
    m.conversation_id AS conversation_id,
    m.mailbox AS mailbox_id,
    s.subject AS subject,
    a.address AS sender,
    {sender_name} AS sender_name,
    b.url AS mailbox_url
FROM messages m
JOIN subjects s ON s.ROWID = m.subject
LEFT JOIN addresses a ON a.ROWID = m.sender
JOIN mailboxes b ON b.ROWID = m.mailbox
"""


def _select(conn: sqlite3.Connection) -> str:
    """The message SELECT, with the sender's display name where Mail keeps
    it (addresses.comment; older databases have no such column)."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(addresses)")}
    return _SELECT.format(sender_name="a.comment" if "comment" in columns else "''")


def _account_for(row: sqlite3.Row) -> tuple[str, str]:
    """(account name, account id) for a row."""
    accounts = _mail.accounts()
    for account in accounts:
        if account.gmail and row["mailbox_id"] == account.all_mail_mailbox:
            return account.name, account.account_id
        if row["mailbox_url"] == account.inbox_url:
            return account.name, account.account_id
    url = str(row["mailbox_url"] or "")
    for account in accounts:  # another folder of the account (Sent, Archive)
        if url.startswith(_account_prefix(account)):
            return account.name, account.account_id
    return "Unknown", ""


def _account_prefix(account: Any) -> str:
    return str(account.inbox_url).rsplit("/", 1)[0] + "/"


_SENT_FOLDER = re.compile(r"^(sent|sent items|sent messages|sent mail)$", re.IGNORECASE)


def _account_mailboxes(conn: sqlite3.Connection, account: Any) -> tuple[List[int], List[int]]:
    """(every folder id, Sent folder ids) of *account*."""
    from urllib.parse import unquote

    prefix = _account_prefix(account)
    every: List[int] = []
    sent: List[int] = []
    for row_id, url in conn.execute("SELECT ROWID, url FROM mailboxes"):
        url = str(url or "")
        if not url.startswith(prefix):
            continue
        every.append(int(row_id))
        name = unquote(url.rstrip("/").rsplit("/", 1)[-1]).strip()
        if _SENT_FOLDER.match(name):
            sent.append(int(row_id))
    if account.all_mail_mailbox is not None and account.all_mail_mailbox not in every:
        every.append(int(account.all_mail_mailbox))
    return every, sent


def _recipients(conn: sqlite3.Connection, row_id: int) -> List[str]:
    """Who a message was sent to ("Priya Raman <priya@…>" or the address)."""
    for sql in (
        "SELECT a.address, a.comment FROM recipients r JOIN addresses a "
        "ON a.ROWID = r.address WHERE r.message = ? AND r.type = 0 ORDER BY r.ROWID",
        "SELECT a.address, '' FROM recipients r JOIN addresses a "
        "ON a.ROWID = r.address WHERE r.message = ? ORDER BY r.ROWID",
    ):
        try:
            rows = conn.execute(sql, [row_id]).fetchall()
        except sqlite3.Error:
            continue
        found = []
        for address, comment in rows:
            name, addr = parseaddr(str(address or ""))
            label = str(comment or "").strip() or name or addr
            if label:
                found.append(label)
        return found
    return []


def search_sent(
    *,
    account: str = "",
    to: str = "",
    days_back: int = 365,
    limit: int = 5,
) -> List[MailRef]:
    """Mail you sent, newest first: from each account's Sent folder, plus
    messages from your own address elsewhere in the account (Gmail keeps
    sent mail in All Mail)."""
    limit = max(1, min(int(limit), MAX_LIMIT))
    chosen = [
        a for a in _mail.accounts()
        if not account or a.name.casefold() == account.strip().casefold()
    ]
    if not chosen:
        return []
    own = sorted(_mail._own_addresses())
    since = datetime.now(timezone.utc) - timedelta(days=max(1, int(days_back)))
    conn = _connect()
    try:
        mail_time = _mail.MailTime.detect(conn)
        clauses: list = []
        params: list = []
        for acct in chosen:
            every, sent = _account_mailboxes(conn, acct)
            if sent:
                clauses.append(f"m.mailbox IN ({','.join('?' * len(sent))})")
                params += sent
            if own and every:
                mine = " OR ".join("a.address LIKE ? ESCAPE '\\'" for _ in own)
                clauses.append(f"(m.mailbox IN ({','.join('?' * len(every))}) AND ({mine}))")
                params += every + [_like(addr) for addr in own]
        if not clauses:
            return []
        where = [
            "m.deleted = 0",
            "COALESCE(m.date_sent, m.date_received) >= ?",
            "(" + " OR ".join(clauses) + ")",
        ]
        sql = (
            _select(conn) + " WHERE " + " AND ".join(where)
            + " ORDER BY COALESCE(m.date_sent, m.date_received) DESC LIMIT ?"
        )
        scan = limit if not to.strip() else MAX_LIMIT * 4
        rows = conn.execute(sql, [mail_time.to_db(since.timestamp()), *params, scan]).fetchall()
        refs: List[MailRef] = []
        for row in rows:
            ref = _row_to_ref(row, mail_time)
            if ref is None:
                continue
            ref.recipients = _recipients(conn, ref.row_id)
            if to.strip():
                wanted = to.strip().casefold()
                if not any(wanted in r.casefold() for r in ref.recipients):
                    continue
            refs.append(ref)
            if len(refs) >= limit:
                break
    finally:
        conn.close()
    return refs


def with_body(ref: MailRef) -> MailRef:
    """*ref* with its message text loaded from Mail's files."""
    ref.body, ref.body_available, ref.headers = _load_body(ref)
    return ref


def _row_to_ref(row: sqlite3.Row, mail_time: Any = None) -> Optional[MailRef]:
    received = row["date_received"] or row["date_sent"]
    if received is None:
        return None
    name, _ = _account_for(row)
    sender_name, address = parseaddr(str(row["sender"] or ""))
    try:
        sender_name = str(row["sender_name"] or "").strip() or sender_name
    except (IndexError, KeyError):
        pass
    return MailRef(
        message_id=f"m{int(row['row_id'])}",
        account=name,
        sender=address or sender_name or "Unknown sender",
        sender_name=sender_name,
        subject=str(row["subject"] or "").strip() or "(No subject)",
        received=datetime.fromtimestamp(
            mail_time.to_unix(received) if mail_time else float(received), timezone.utc
        ).astimezone(_mail._LOCAL_TZ),
        unread=not bool(row["is_read"]),
        flagged=bool(row["is_flagged"]),
        conversation_id=str(row["conversation_id"] or ""),
        row_id=int(row["row_id"]),
    )


def recent_senders(days_back: int = 60, limit: int = 300) -> List[tuple]:
    """(address, display name, messages) for who emailed you in the last
    *days_back* days, most frequent first. Addresses and names only: no
    subjects or message text."""
    since = datetime.now(timezone.utc) - timedelta(days=max(1, int(days_back)))
    scope_sql, scope_params = _scope()
    conn = _connect()
    try:
        mail_time = _mail.MailTime.detect(conn)
        for name_column in ("MAX(a.comment)", "''"):  # older databases have no comment column
            sql = (
                f"SELECT a.address AS address, {name_column} AS name, COUNT(*) AS n FROM messages m "
                "LEFT JOIN addresses a ON a.ROWID = m.sender JOIN mailboxes b ON b.ROWID = m.mailbox "
                f"WHERE m.deleted = 0 AND COALESCE(m.date_received, m.date_sent) >= ? AND {scope_sql} "
                "AND a.address IS NOT NULL GROUP BY a.address ORDER BY n DESC LIMIT ?"
            )
            try:
                rows = conn.execute(sql, [mail_time.to_db(since.timestamp()), *scope_params, int(limit)]).fetchall()
                break
            except sqlite3.OperationalError:
                rows = []
    finally:
        conn.close()
    out = []
    for row in rows:
        name, address = parseaddr(str(row["address"] or ""))
        out.append(((address or "").lower(), str(row["name"] or name or "").strip(), int(row["n"])))
    return out


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _connect() -> sqlite3.Connection:
    conn = _mail._open_mail_db()
    if conn is None:
        raise RuntimeError("Could not open the local Apple Mail database.")
    conn.row_factory = sqlite3.Row
    return conn


def search_messages(
    query: str = "",
    *,
    sender: str = "",
    account: str = "",
    days_back: int = 90,
    limit: int = 10,
    search_bodies: bool = False,
    unread_only: bool = False,
) -> List[MailRef]:
    """Newest-first messages whose subject/sender match every query word."""
    limit = max(1, min(int(limit), MAX_LIMIT))
    since = datetime.now(timezone.utc) - timedelta(days=max(1, int(days_back)))
    scope_sql, scope_params = _scope()
    where = [
        "m.deleted = 0",
        "COALESCE(m.date_received, m.date_sent) >= ?",
        scope_sql,
    ]
    params: list = [since.timestamp(), *scope_params]
    if sender.strip():
        where.append("a.address LIKE ? ESCAPE '\\'")
        params.append(_like(sender.strip()))
    if unread_only:
        where.append("m.read = 0")
    terms = [t for t in re.split(r"\s+", query.strip()) if t]

    def run(term_sql: list, term_params: list, row_limit: int) -> List[MailRef]:
        conn = _connect()
        sql = (
            _select(conn)
            + " WHERE "
            + " AND ".join(where + term_sql)
            + " ORDER BY COALESCE(m.date_received, m.date_sent) DESC LIMIT ?"
        )
        try:
            mail_time = _mail.MailTime.detect(conn)
            # params[0] is the cutoff in Unix time; convert for this database.
            run_params = [mail_time.to_db(params[0]), *params[1:]]
            rows = conn.execute(sql, [*run_params, *term_params, row_limit]).fetchall()
        finally:
            conn.close()
        refs = [_row_to_ref(row, mail_time) for row in rows]
        return [
            ref
            for ref in refs
            if ref is not None
            and (not account or ref.account.casefold() == account.strip().casefold())
        ]

    term_sql = []
    term_params: list = []
    for term in terms:
        term_sql.append(
            "(s.subject LIKE ? ESCAPE '\\' OR a.address LIKE ? ESCAPE '\\')"
        )
        term_params += [_like(term), _like(term)]
    results = run(term_sql, term_params, limit if not account else MAX_LIMIT * 4)
    results = results[:limit]

    if search_bodies and terms and len(results) < limit:
        seen = {ref.row_id for ref in results}
        for ref in run([], [], BODY_SCAN_LIMIT):
            if len(results) >= limit:
                break
            if ref.row_id in seen:
                continue
            body, _, _ = _load_body(ref)
            text = f"{ref.subject}\n{body}".casefold()
            if all(term.casefold() in text for term in terms):
                results.append(ref)
    return results


def get_message(message_id: str) -> Optional[MailRef]:
    """One message with its body (or None if the id is unknown/out of scope)."""
    row_id = parse_message_id(message_id)
    if row_id is None:
        return None
    scope_sql, scope_params = _scope()
    conn = _connect()
    try:
        mail_time = _mail.MailTime.detect(conn)
        row = conn.execute(
            _select(conn) + f" WHERE m.ROWID = ? AND m.deleted = 0 AND {scope_sql}",
            [row_id, *scope_params],
        ).fetchone()
        if row is None:  # mail you sent, in an account's Sent folder
            sent_ids = [i for a in _mail.accounts() for i in _account_mailboxes(conn, a)[1]]
            if sent_ids:
                row = conn.execute(
                    _select(conn) + f" WHERE m.ROWID = ? AND m.deleted = 0 AND m.mailbox IN ({','.join('?' * len(sent_ids))})",
                    [row_id, *sent_ids],
                ).fetchone()
        recipients = _recipients(conn, row_id) if row is not None else []
    finally:
        conn.close()
    ref = _row_to_ref(row, mail_time) if row is not None else None
    if ref is not None:
        ref.recipients = recipients
    if ref is None:
        return None
    ref.body, ref.body_available, ref.headers = _load_body(ref)
    return ref


def get_thread(message_id: str, limit: int = 10) -> List[MailRef]:
    """Messages in the same conversation, oldest first."""
    ref = get_message(message_id)
    if ref is None:
        return []
    if not ref.conversation_id or ref.conversation_id == "0":
        return [ref]
    scope_sql, scope_params = _scope()
    conn = _connect()
    try:
        mail_time = _mail.MailTime.detect(conn)
        rows = conn.execute(
            _select(conn)
            + f" WHERE m.conversation_id = ? AND m.deleted = 0 AND {scope_sql}"
            + " ORDER BY COALESCE(m.date_received, m.date_sent) ASC LIMIT ?",
            [ref.conversation_id, *scope_params, max(1, min(int(limit), MAX_LIMIT))],
        ).fetchall()
    finally:
        conn.close()
    thread = [r for r in (_row_to_ref(row, mail_time) for row in rows) if r is not None]
    for item in thread:
        item.body, item.body_available, item.headers = _load_body(item)
    return thread or [ref]


# ---------------------------------------------------------------------------
# Locating .emlx files (index cached, rebuilt at most every few minutes)
# ---------------------------------------------------------------------------

_INDEX_TTL = 300.0
_index_lock = threading.Lock()
_index: Dict[str, tuple[float, Dict[str, Path]]] = {}


def _account_root(account_name: str) -> Optional[Path]:
    root = _mail.mail_root()
    if root is None:
        return None
    for account in _mail.accounts():
        if account.name != account_name:
            continue
        if account.gmail:
            for candidate in sorted(
                (root / account.account_id).glob("*.mbox/All Mail.mbox")
            ):
                return candidate
        return root / account.account_id
    return None


def _build_index(root: Path) -> Dict[str, Path]:
    found: Dict[str, Path] = {}
    for path in root.rglob("*.partial.emlx"):
        found.setdefault(path.name.removesuffix(".partial.emlx"), path)
    for path in root.rglob("*.emlx"):
        if not path.name.endswith(".partial.emlx"):
            found[path.name.removesuffix(".emlx")] = path
    return found


def _locate_emlx(account_name: str, row_id: int) -> Optional[Path]:
    root = _account_root(account_name)
    if root is None or not root.is_dir():
        return None
    key = str(root)
    with _index_lock:
        built_at, index = _index.get(key, (0.0, {}))
        path = index.get(str(row_id))
        if path is not None and path.exists():
            return path
        if time.monotonic() - built_at < _INDEX_TTL and index:
            return None
        index = _build_index(root)
        _index[key] = (time.monotonic(), index)
        return index.get(str(row_id))


def _load_body(ref: MailRef) -> tuple[str, bool, dict]:
    path = _locate_emlx(ref.account, ref.row_id)
    if path is None:
        return "", False, {}
    return _mail._unpack_emlx(_mail._read_emlx(path))


def message_html(ref: MailRef, limit: int = 400_000) -> str:
    """The message's HTML parts, raw (for reading structured data such as an
    airline's flight reservation). Empty when the message isn't on this Mac."""
    from email import policy
    from email.parser import BytesParser

    path = _locate_emlx(ref.account, ref.row_id)
    if path is None:
        return ""
    try:
        raw = path.read_bytes()
        prefix, _, payload = raw.partition(b"\n")
        message = BytesParser(policy=policy.default).parsebytes(payload[: int(prefix.strip())])
    except (OSError, ValueError, TypeError):
        return ""
    parts = []
    for part in message.walk():
        if part.get_content_type() == "text/html" and part.get_content_disposition() != "attachment":
            try:
                content = part.get_content()
            except Exception:  # noqa: BLE001
                continue
            if isinstance(content, str):
                parts.append(content)
    return "\n".join(parts)[:limit]
