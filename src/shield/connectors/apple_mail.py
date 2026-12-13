"""Read locally synchronized Apple Mail messages from macOS Mail's database."""

from __future__ import annotations

import html
import sqlite3
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterator, List, Optional
from zoneinfo import ZoneInfo

from shield.connectors._stubs import BaseConnector, Document, SyncStatus
from shield.connectors.apple_mail_accounts import (
    MailAccount,
    account_display_names,
    discover_accounts,
    gmail_inbox_sql,
    newest_mail_dir,
)
from shield.core.registry import ConnectorRegistry

# Overrides, mainly for tests. Left empty, the Mail data folder, database and
# accounts are discovered on this Mac (see apple_mail_accounts).
_MAIL_DB: Optional[Path] = None
_MAIL_ROOT: Optional[Path] = None
_ACCOUNTS: tuple = ()
_LOCAL_TZ = ZoneInfo("America/New_York")
# Legacy defaults for (name, id, url) overrides naming an account "Gmail".
GMAIL_ALL_MAIL_MAILBOX = 50
GMAIL_NOT_INBOX_LABEL = 72
_MAX_BODY_CHARS = 3000


def _mail_config() -> Any:
    try:
        from shield.core.config import load_config

        return load_config().mail
    except Exception:  # noqa: BLE001
        return None


def mail_root() -> Optional[Path]:
    """Apple Mail's data folder (``~/Library/Mail/V<n>``)."""
    if _MAIL_ROOT is not None:
        return _MAIL_ROOT
    cfg = _mail_config()
    if cfg is not None and cfg.data_dir:
        return Path(cfg.data_dir).expanduser()
    return newest_mail_dir()


def mail_db() -> Optional[Path]:
    if _MAIL_DB is not None:
        return _MAIL_DB
    root = mail_root()
    return root / "MailData" / "Envelope Index" if root else None


def accounts() -> List[MailAccount]:
    """Accounts to read: the override if set, else discovered on this Mac."""
    if _ACCOUNTS:
        return [_legacy_account(entry) for entry in _ACCOUNTS]
    conn = _open_mail_db()
    if conn is None:
        return []
    cfg = _mail_config()
    names = account_display_names()
    if cfg is not None:
        names.update({str(k): str(v) for k, v in (cfg.account_names or {}).items()})
    try:
        return discover_accounts(
            conn,
            names=names,
            exclude=list(getattr(cfg, "exclude_accounts", []) or []),
            gmail_mode=str(getattr(cfg, "gmail_inbox_mode", "auto") or "auto"),
            gmail_exclude_label=int(getattr(cfg, "gmail_exclude_label", 0) or 0),
        )
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def _legacy_account(entry: Any) -> MailAccount:
    if isinstance(entry, MailAccount):
        return entry
    name, account_id, inbox_url = entry
    gmail = name == "Gmail"
    return MailAccount(
        name=name,
        account_id=account_id,
        inbox_url=inbox_url,
        gmail=gmail,
        all_mail_mailbox=GMAIL_ALL_MAIL_MAILBOX if gmail else None,
        exclude_label=GMAIL_NOT_INBOX_LABEL if gmail else None,
    )


class _HTMLTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        value = data.strip()
        if value:
            self.parts.append(value)

    def text(self) -> str:
        return " ".join(self.parts)


def _html_to_text(value: str) -> str:
    parser = _HTMLTextParser()
    try:
        parser.feed(value)
        return html.unescape(parser.text())
    except Exception:
        return ""


def _message_body(message) -> str:
    """Extract readable text while excluding attachment payloads."""
    plain_parts: list[str] = []
    html_parts: list[str] = []

    parts = message.walk() if message.is_multipart() else [message]

    for part in parts:
        if part.is_multipart():
            continue
        if part.get_content_disposition() == "attachment":
            continue
        if part.get_filename():
            continue

        content_type = part.get_content_type()
        if content_type not in ("text/plain", "text/html"):
            continue

        try:
            content = part.get_content()
        except Exception:
            continue

        if not isinstance(content, str):
            continue

        if content_type == "text/plain":
            plain_parts.append(content)
        else:
            html_parts.append(_html_to_text(content))

    result = "\n".join(plain_parts).strip()
    if not result:
        result = "\n".join(html_parts).strip()

    return result[:_MAX_BODY_CHARS]


def _gmail_all_mail_root(account: MailAccount) -> Path:
    root = mail_root()
    if root is None:
        raise RuntimeError("Apple Mail data folder not found.")
    for candidate in sorted((root / account.account_id).glob("*.mbox/All Mail.mbox")):
        return candidate
    raise RuntimeError(f"Gmail All Mail folder not found for {account.name}.")


_GMAIL_SELECT = """
    SELECT
        m.ROWID AS row_id,
        m.message_id AS rfc_message_id,
        m.date_received AS date_received,
        m.read AS read_value,
        m.flagged AS flagged_value,
        s.subject AS subject,
        a.address AS sender
    FROM messages m
    JOIN subjects s ON s.ROWID = m.subject
    LEFT JOIN addresses a ON a.ROWID = m.sender
    WHERE {condition}
      AND m.deleted = 0
      AND m.date_received >= ?
    ORDER BY m.date_received DESC
    LIMIT ?
"""


# ---------------------------------------------------------------------------
# How this Mail database stores dates
# ---------------------------------------------------------------------------

#: Seconds between 1970-01-01 and 2001-01-01 (Apple's "reference date").
_APPLE_EPOCH = 978307200.0


class MailTime:
    """Converts between Unix time and the numbers this database stores.

    Older Mail versions store seconds since 1970; some store seconds since
    2001 (Apple's reference date) or milliseconds. The newest message tells
    which: a Unix "now" is about 1.7e9, an Apple-reference "now" about 7.8e8,
    and milliseconds are a thousand times larger.
    """

    def __init__(
        self, scale: float = 1.0, offset: float = 0.0, newest: Optional[float] = None
    ):
        self.scale, self.offset, self.newest = scale, offset, newest

    @classmethod
    def detect(cls, conn: sqlite3.Connection) -> "MailTime":
        try:
            row = conn.execute(
                "SELECT MAX(COALESCE(date_received, date_sent)) FROM messages"
            ).fetchone()
        except sqlite3.Error:
            return cls()
        value = float(row[0]) if row and row[0] is not None else None
        if value is None or value <= 0:
            return cls(newest=value)
        scale = 1000.0 if value > 1e11 else 1.0
        seconds = value / scale
        offset = _APPLE_EPOCH if 3e8 < seconds < 1.25e9 else 0.0
        return cls(scale, offset, value)

    def to_db(self, unix_seconds: float) -> float:
        return (unix_seconds - self.offset) * self.scale

    def to_unix(self, value: Any) -> float:
        return float(value) / self.scale + self.offset

    def describe(self) -> str:
        base = "seconds since 2001" if self.offset else "seconds since 1970"
        if self.scale != 1.0:
            base = base.replace("seconds", "milliseconds")
        return base


def briefing_scope() -> str:
    """ "received" (default) or "inbox": see [mail] briefing_scope."""
    config = _mail_config()
    scope = str(getattr(config, "briefing_scope", "received") or "received").lower()
    return scope if scope in ("received", "inbox") else "received"


def _own_addresses() -> set:
    from shield.connectors.apple_mail_accounts import own_addresses

    try:
        return own_addresses()
    except Exception:  # noqa: BLE001
        return set()


def _read_gmail_inbox(
    since: datetime,
    max_messages: int,
    account: Optional[MailAccount] = None,
    notes: Optional[list] = None,
    scope: str = "inbox",
) -> list[Document]:
    """Recent Gmail Inbox messages from local All Mail and its emlx files.

    Gmail stores every message once in "All Mail" and marks Inbox membership
    with a label. If the Inbox label matches nothing while All Mail has mail
    in the window ("auto" mode), all of All Mail is used and a note is added.
    """
    if account is None:
        account = next((a for a in accounts() if a.gmail), None)
        if account is None:
            raise RuntimeError("No Gmail account found in Apple Mail.")
    if account.all_mail_mailbox is None:
        raise RuntimeError(f"Gmail All Mail mailbox not found for {account.name}.")

    total_limit = max(1, int(max_messages))
    documents: list[Document] = []
    gmail_root = _gmail_all_mail_root(account)

    # Index local message files once. Prefer complete files over partial files.
    emlx_by_id: dict[str, Path] = {}
    for path in gmail_root.rglob("*.partial.emlx"):
        emlx_by_id.setdefault(path.name.removesuffix(".partial.emlx"), path)
    for path in gmail_root.rglob("*.emlx"):
        if not path.name.endswith(".partial.emlx"):
            emlx_by_id[path.name.removesuffix(".emlx")] = path

    conn = _open_mail_db()
    if conn is None:
        raise RuntimeError("Could not open the local Apple Mail database.")

    fallback = False
    try:
        if scope == "received":
            # All Mail holds everything once (Spam and Trash are separate);
            # messages you sent are dropped below.
            condition, params = "m.mailbox = ?", [account.all_mail_mailbox]
        else:
            condition, params = gmail_inbox_sql(account)
        mail_time = MailTime.detect(conn)
        rows = conn.execute(
            _GMAIL_SELECT.format(condition=condition),
            [*params, mail_time.to_db(since.timestamp()), total_limit],
        ).fetchall()
        if not rows and scope != "received" and account.inbox_label is not None:
            all_rows = conn.execute(
                _GMAIL_SELECT.format(condition="m.mailbox = ?"),
                [
                    account.all_mail_mailbox,
                    mail_time.to_db(since.timestamp()),
                    total_limit,
                ],
            ).fetchall()
            if all_rows:
                rows, fallback = all_rows, True
                if notes is not None:
                    notes.append(
                        f"{account.name}: Inbox label matched nothing; using all "
                        "of All Mail. Check with `shield mail doctor`."
                    )
    except sqlite3.Error as exc:
        raise RuntimeError(f"Gmail All Mail query failed: {exc}") from exc
    finally:
        conn.close()

    own = _own_addresses() if scope == "received" else set()
    for row in rows:
        mail_id = str(row["row_id"])
        if own and parseaddr(row["sender"] or "")[1].lower() in own:
            continue  # you sent it

        try:
            timestamp = datetime.fromtimestamp(
                mail_time.to_unix(row["date_received"]),
                tz=timezone.utc,
            ).astimezone(_LOCAL_TZ)
        except (ValueError, TypeError, OSError):
            continue

        sender_header = row["sender"] or ""
        sender_name, sender_address = parseaddr(sender_header)
        sender = sender_address or sender_name or "Unknown sender"

        subject = (row["subject"] or "").strip() or "(No subject)"

        # Read the body directly from the local Apple Mail message file.
        emlx_path = emlx_by_id.get(mail_id)
        body = ""
        body_available = False
        headers: dict = {}

        if emlx_path is not None:
            body, body_available, headers = _unpack_emlx(_read_emlx(emlx_path))

        rfc_message_id = row["rfc_message_id"] or ""

        documents.append(
            Document(
                doc_id=f"apple_mail:gmail:{mail_id}",
                source="apple_mail",
                doc_type="email",
                title=subject,
                author=sender,
                participants=[sender],
                content=body[:_MAX_BODY_CHARS],
                timestamp=timestamp,
                thread_id=rfc_message_id,
                metadata={
                    "account": account.name,
                    "unread": not bool(row["read_value"]),
                    "flagged": bool(row["flagged_value"]),
                    "body_available": body_available,
                    "sender_name": headers.get("from_name", "") or sender_name,
                    "mail_headers": headers,
                    "mailbox": (
                        "All Mail"
                        if scope == "received" or not fallback
                        else "All Mail (unfiltered)"
                    ),
                    "message_id": rfc_message_id,
                    "mail_id": mail_id,
                },
            )
        )

    return documents


def _header_signals(message) -> dict:
    """Extract the few headers the digest classifier uses; never the body.

    These identify bulk and automated mail far more reliably than wording:
    mailing lists set ``List-Unsubscribe``/``List-Id``, bulk senders set
    ``Precedence: bulk``, and machine-generated mail sets ``Auto-Submitted``.
    """

    def _get(name: str) -> str:
        try:
            value = message.get(name)
        except Exception:  # malformed header
            return ""
        return str(value or "").strip()

    from_name, _ = parseaddr(_get("From"))
    has_calendar = False
    try:
        for part in message.walk():
            if part.get_content_type() == "text/calendar":
                has_calendar = True
                break
    except Exception:
        pass
    return {
        "from_name": from_name.strip().strip('"'),
        "list_unsubscribe": bool(_get("List-Unsubscribe")),
        "list_id": bool(_get("List-Id")),
        "precedence": _get("Precedence").lower(),
        "auto_submitted": _get("Auto-Submitted").lower(),
        "has_calendar": has_calendar,
    }


def _read_emlx(path: Path) -> tuple[str, bool, dict]:
    """Read an Apple Mail .emlx file: (body text, body available, header signals)."""
    try:
        raw = path.read_bytes()
        prefix, separator, payload = raw.partition(b"\n")

        if not separator:
            return "", False, {}

        # Apple Mail prefixes the RFC822 message with its byte length.
        message_length = int(prefix.strip())
        if message_length <= 0 or len(payload) < message_length:
            return "", False, {}

        # Exclude trailing Apple plist metadata.
        message_bytes = payload[:message_length]
        message = BytesParser(policy=policy.default).parsebytes(message_bytes)

        body = _message_body(message)
        return body, bool(body.strip()), _header_signals(message)
    except (OSError, ValueError, TypeError):
        return "", False, {}


def _unpack_emlx(result) -> tuple[str, bool, dict]:
    """Accept (body, available) or (body, available, headers)."""
    body, available, *rest = result
    headers = rest[0] if rest and isinstance(rest[0], dict) else {}
    return body, available, headers


def _stats(documents: list, error: str = "") -> dict:
    """Coverage for one account: how many messages, how many with a body."""
    return {
        "fetched": len(documents),
        "with_body": sum(1 for doc in documents if doc.metadata.get("body_available")),
        "error": error,
    }


def _open_mail_db() -> Optional[sqlite3.Connection]:
    db = mail_db()
    if db is None:
        return None
    try:
        uri = db.resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn
    except (sqlite3.Error, OSError):
        return None


@ConnectorRegistry.register("apple_mail")
class AppleMailConnector(BaseConnector):
    """Read the Outlook Inbox already synchronized by macOS Apple Mail."""

    connector_id = "apple_mail"
    display_name = "Apple Mail (local)"
    auth_type = "local"

    def __init__(
        self,
        max_messages: Optional[int] = None,
        max_per_account: int = 200,
    ) -> None:
        # ``max_messages`` caps the combined result (None = no cap; the digest
        # collector ranks and selects). ``max_per_account`` bounds each query.
        self.max_messages = None if max_messages is None else max(1, int(max_messages))
        self.max_per_account = max(1, int(max_per_account))
        if self.max_messages is not None:
            self.max_per_account = min(self.max_per_account, self.max_messages)
        #: Per-account coverage from the last sync: fetched, with_body, error.
        self.account_stats: dict[str, dict] = {}
        self._items_synced = 0
        self._items_total = 0
        self._last_sync: Optional[datetime] = None
        self._error: Optional[str] = None

    def is_connected(self) -> bool:
        db = mail_db()
        root = mail_root()
        if db is None or root is None or not db.is_file():
            return False

        # One missing account must not disable mail entirely; sync() reports
        # missing accounts in ``account_stats``.
        if not any((root / a.account_id).is_dir() for a in accounts()):
            return False

        conn = _open_mail_db()
        if conn is None:
            return False

        try:
            conn.execute("SELECT 1 FROM mailboxes LIMIT 1").fetchone()
            return True
        except sqlite3.Error:
            return False
        finally:
            conn.close()

    def disconnect(self) -> None:
        # The connector holds no credentials or persistent session.
        pass

    def sync_status(self) -> SyncStatus:
        return SyncStatus(
            state="error" if self._error else "idle",
            items_synced=self._items_synced,
            items_total=self._items_total,
            last_sync=self._last_sync,
            error=self._error,
        )

    def sync(
        self,
        *,
        since: Optional[datetime] = None,
        cursor: Optional[str] = None,
    ) -> Iterator[Document]:
        self._error = None
        self._items_synced = 0
        self._items_total = 0
        self.account_stats = {}
        self.newest_stored: Optional[float] = None

        conn = _open_mail_db()
        if conn is None:
            self._error = "Could not open the local Apple Mail database."
            return

        if since is None:
            since = datetime.now(timezone.utc) - timedelta(hours=24)
        elif since.tzinfo is None:
            since = since.replace(tzinfo=_LOCAL_TZ)

        mail_time = MailTime.detect(conn)
        # When the Mail app last stored a message: if it stopped syncing,
        # an empty window means "Mail is behind", not "no email".
        self.newest_stored = (
            mail_time.to_unix(mail_time.newest)
            if mail_time.newest and mail_time.newest > 0
            else None
        )
        cutoff = since.timestamp()
        db_cutoff = mail_time.to_db(cutoff)
        scope = briefing_scope()
        own = _own_addresses() if scope == "received" else set()

        query = """
            SELECT
                m.ROWID AS row_id,
                m.date_received AS date_received,
                m.date_sent AS date_sent,
                m.read AS is_read,
                m.flagged AS is_flagged,
                m.conversation_id AS conversation_id,
                s.subject AS subject,
                a.address AS sender
            FROM messages m
            JOIN subjects s ON s.ROWID = m.subject
            LEFT JOIN addresses a ON a.ROWID = m.sender
            JOIN mailboxes b ON b.ROWID = m.mailbox
            WHERE {where}
              AND m.deleted = 0
              AND COALESCE(m.date_received, m.date_sent) >= ?
            ORDER BY COALESCE(m.date_received, m.date_sent) DESC
            LIMIT ?
        """

        account_documents: list[list[Document]] = []
        self.notes: list[str] = []
        root = mail_root()
        mail_accounts = accounts()
        if root is None or not mail_accounts:
            self._error = "No Apple Mail accounts found on this Mac."
            conn.close()
            return

        try:
            # Fetch a bounded set from each account. The final selection
            # is round-robin so high-volume accounts cannot monopolize it.
            for account in mail_accounts:
                account_name, account_id, inbox_url = account

                # Gmail keeps messages in All Mail; Inbox is a label.
                if account.gmail:
                    try:
                        gmail_documents = _read_gmail_inbox(
                            datetime.fromtimestamp(
                                float(cutoff),
                                timezone.utc,
                            ),
                            self.max_per_account,
                            account,
                            self.notes,
                            scope=scope,
                        )
                    except RuntimeError as exc:
                        self._error = str(exc)
                        self.account_stats[account_name] = _stats([], str(exc))
                        account_documents.append([])
                        continue

                    self.account_stats[account_name] = _stats(gmail_documents)
                    account_documents.append(gmail_documents)
                    continue

                account_root = root / account_id
                if not account_root.is_dir():
                    self.account_stats[account_name] = _stats(
                        [], "Account folder not found in Apple Mail."
                    )
                    account_documents.append([])
                    continue

                # All other accounts use the local Mail database.
                if scope == "received":
                    from shield.connectors.apple_mail_accounts import (
                        received_mailbox_ids,
                    )

                    box_ids = received_mailbox_ids(conn, account) or [-1]
                    marks = ",".join("?" * len(box_ids))
                    rows = conn.execute(
                        query.format(where=f"m.mailbox IN ({marks})"),
                        (*box_ids, db_cutoff, self.max_per_account),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        query.format(where="b.url = ?"),
                        (inbox_url, db_cutoff, self.max_per_account),
                    ).fetchall()

                documents: list[Document] = []

                # Index local message files once per account.
                # Prefer complete .emlx files over partial files.
                emlx_by_id: dict[str, Path] = {}

                for path in account_root.rglob("*.partial.emlx"):
                    mail_id = path.name.removesuffix(".partial.emlx")
                    emlx_by_id.setdefault(mail_id, path)

                for path in account_root.rglob("*.emlx"):
                    mail_id = path.name.removesuffix(".emlx")
                    emlx_by_id[mail_id] = path

                seen_keys: set = set()
                for row in rows:
                    row_id = int(row["row_id"])
                    sender_addr = parseaddr(str(row["sender"] or ""))[1].lower()
                    if own and sender_addr in own:
                        continue  # you sent it
                    # The same message can sit in two folders (IMAP copies).
                    key = (row["subject"], sender_addr, row["date_received"])
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    emlx_path = emlx_by_id.get(str(row_id))

                    body = ""
                    body_available = False
                    headers: dict = {}

                    if emlx_path is not None:
                        body, body_available, headers = _unpack_emlx(
                            _read_emlx(emlx_path)
                        )

                    sender_header = str(row["sender"] or "").strip()

                    sender_name, sender_address = parseaddr(sender_header)

                    sender = sender_address or sender_name or "Unknown sender"

                    subject = str(row["subject"] or "").strip() or "(No subject)"

                    received = row["date_received"]
                    if received is None:
                        received = row["date_sent"]

                    if received is None:
                        continue

                    timestamp = datetime.fromtimestamp(
                        mail_time.to_unix(received), timezone.utc
                    ).astimezone(_LOCAL_TZ)

                    documents.append(
                        Document(
                            doc_id=(f"apple_mail:{account_id}:{row_id}"),
                            source="apple_mail",
                            doc_type="email",
                            title=subject,
                            author=sender,
                            participants=[sender],
                            content=body,
                            timestamp=timestamp,
                            thread_id=str(row["conversation_id"] or ""),
                            metadata={
                                "account": account_name,
                                "unread": not bool(row["is_read"]),
                                "flagged": bool(row["is_flagged"]),
                                "body_available": body_available,
                                "sender_name": (
                                    headers.get("from_name", "") or sender_name
                                ),
                                "mail_headers": headers,
                                "mailbox": (
                                    "Inbox" if scope == "inbox" else "Received"
                                ),
                            },
                        )
                    )

                self.account_stats[account_name] = _stats(documents)
                account_documents.append(documents)
        except sqlite3.Error as exc:
            self._error = f"Apple Mail database query failed: {exc}"
            return
        finally:
            conn.close()

        # Interleave accounts so, when a total cap is set, one high-volume
        # Inbox does not consume the entire limit.
        documents = []
        longest = max(
            (len(items) for items in account_documents),
            default=0,
        )
        cap = self.max_messages

        for index in range(longest):
            for account_items in account_documents:
                if index < len(account_items):
                    documents.append(account_items[index])
                    if cap is not None and len(documents) >= cap:
                        break

            if cap is not None and len(documents) >= cap:
                break

        documents.sort(
            key=lambda doc: doc.timestamp,
            reverse=True,
        )

        self._items_total = len(documents)
        self._items_synced = len(documents)
        self._last_sync = datetime.now(timezone.utc)

        yield from documents
