"""Data source connectors for Deep Research."""

from shield.connectors._stubs import (
    Attachment,
    BaseConnector,
    Document,
    SyncStatus,
)
from shield.connectors.store import KnowledgeStore

__all__ = ["Attachment", "BaseConnector", "Document", "KnowledgeStore", "SyncStatus"]

# Auto-register built-in connectors
import shield.connectors.obsidian  # noqa: F401

try:
    import shield.connectors.gmail  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.gmail_imap  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.gdrive  # noqa: F401
except ImportError:
    pass  # httpx may not be installed

try:
    import shield.connectors.notion  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.granola  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.gcontacts  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.imessage  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.apple_notes  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.apple_music  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.apple_contacts  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.apple_calendar  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.slack_connector  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.outlook  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.imap  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.gcalendar  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.dropbox  # noqa: F401
except ImportError:
    pass  # httpx may not be installed

try:
    import shield.connectors.whatsapp  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.oura  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.apple_health  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.strava  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.spotify  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.google_tasks  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.weather  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.github_notifications  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.hackernews  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.news_rss  # noqa: F401
except ImportError:
    pass

try:
    import shield.connectors.apple_mail  # noqa: F401
except ImportError:
    pass
