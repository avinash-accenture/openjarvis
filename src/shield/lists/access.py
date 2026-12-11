# ruff: noqa: E501
"""Who may use the shared lists, and the separate key that allows only them.

The lists key (``shield lists key``) lets family members read and change the
lists from their own phones without your API key. It opens only the paths in
LIST_PATHS: never mail, calendar, notes, memory, actions or chat. A Tailscale
login named in ``[server] tailscale_list_only_logins`` is held to the same
paths even if it somehow had your API key.
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path
from typing import Optional, Tuple

from shield.core.paths import get_config_dir

#: The only server paths a lists-only caller may reach.
LIST_PATHS = ("/api/lists", "/api/quick")


def is_list_path(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") or path.startswith(p + "?") for p in LIST_PATHS)


def key_file() -> Path:
    return get_config_dir() / "lists_key"


_cache: Tuple[float, str] = (-1.0, "")


def lists_key() -> str:
    """The current lists key ('' when none has been made)."""
    global _cache
    env = os.environ.get("SHIELD_LISTS_KEY", "").strip()
    if env:
        return env
    path = key_file()
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return ""
    if mtime != _cache[0]:
        _cache = (mtime, path.read_text(encoding="utf-8").strip())
    return _cache[1]


def new_lists_key() -> str:
    """Make (or replace) the lists key; the old one stops working at once."""
    key = f"shield_lists_{secrets.token_urlsafe(24)}"
    path = key_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(key + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)
    return key


def remove_lists_key() -> bool:
    try:
        key_file().unlink()
        return True
    except FileNotFoundError:
        return False


def actor_from_headers(get_header) -> str:
    """Who made a change: the Tailscale user, else "you" (this Mac)."""
    from shield.lists.names import person

    login: Optional[str] = get_header("tailscale-user-login") or ""
    name: Optional[str] = get_header("tailscale-user-name") or ""
    if login:
        return person(login)
    return name.split(" ")[0] if name else "you"
