# ruff: noqa: E501
"""Your devices that turned notifications on, and SHIELD's signing key.

Both live in ~/.shield/push/ (mode 0600). Removing that folder, or
`shield notify off`, stops every notification.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from shield.core.paths import get_config_dir
from shield.push.webpush import (
    PushError,
    allowed_endpoint,
    b64url,
    new_private_key,
    public_bytes,
    unb64url,
)

MAX_DEVICES = 10
_lock = threading.RLock()


def push_dir() -> Path:
    return get_config_dir() / "push"


def _write_private(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "wb") as handle:
        handle.write(data)
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def signing_key():
    """SHIELD's VAPID key: made once, kept on the Mac."""
    from cryptography.hazmat.primitives import serialization

    path = push_dir() / "vapid_private.pem"
    with _lock:
        if path.exists():
            return serialization.load_pem_private_key(path.read_bytes(), password=None)
        key = new_private_key()
        pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        _write_private(path, pem)
        return key


def public_key() -> str:
    """What a browser needs to subscribe (applicationServerKey)."""
    return b64url(public_bytes(signing_key()))


def _file() -> Path:
    return push_dir() / "devices.json"


def devices() -> List[Dict[str, Any]]:
    with _lock:
        try:
            data = json.loads(_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
    return [d for d in data if isinstance(d, dict) and d.get("endpoint")]


def _save(items: List[Dict[str, Any]]) -> None:
    _write_private(_file(), json.dumps(items, indent=2).encode("utf-8"))


def device_id(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode("utf-8")).hexdigest()[:12]


def add(subscription: Dict[str, Any], name: str = "") -> Dict[str, Any]:
    endpoint = str(subscription.get("endpoint") or "")
    keys = subscription.get("keys") or {}
    if not allowed_endpoint(endpoint):
        raise PushError("This browser's push service isn't one SHIELD sends to.")
    try:
        if len(unb64url(str(keys.get("p256dh", "")))) != 65 or len(unb64url(str(keys.get("auth", "")))) != 16:
            raise ValueError
    except ValueError as exc:
        raise PushError("The browser sent invalid notification keys.") from exc
    entry = {
        "id": device_id(endpoint),
        "endpoint": endpoint,
        "keys": {"p256dh": str(keys["p256dh"]), "auth": str(keys["auth"])},
        "name": (name or "Device").strip()[:60],
        "added": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "last_sent": "",
        "last_error": "",
    }
    with _lock:
        items = [d for d in devices() if d["endpoint"] != endpoint]
        if len(items) >= MAX_DEVICES:
            raise PushError(f"At most {MAX_DEVICES} devices; turn one off first.")
        items.append(entry)
        _save(items)
    return public(entry)


def remove(device: str) -> bool:
    """Forget a device by id or endpoint."""
    with _lock:
        items = devices()
        kept = [d for d in items if device not in (d["id"], d["endpoint"])]
        if len(kept) == len(items):
            return False
        _save(kept)
    return True


def remove_all() -> int:
    with _lock:
        count = len(devices())
        _save([])
    return count


def mark(device: str, *, error: str = "") -> None:
    with _lock:
        items = devices()
        for d in items:
            if d["id"] == device:
                if error:
                    d["last_error"] = error[:200]
                else:
                    d["last_sent"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    d["last_error"] = ""
        _save(items)


def public(entry: Dict[str, Any]) -> Dict[str, Any]:
    """A device as shown in Settings (no keys)."""
    from urllib.parse import urlsplit

    return {
        "id": entry["id"],
        "name": entry.get("name", ""),
        "service": urlsplit(entry["endpoint"]).hostname,
        "added": entry.get("added", ""),
        "last_sent": entry.get("last_sent", ""),
        "last_error": entry.get("last_error", ""),
    }


def find(endpoint: str) -> Optional[Dict[str, Any]]:
    return next((d for d in devices() if d["endpoint"] == endpoint), None)
