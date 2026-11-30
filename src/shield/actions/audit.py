"""Local, append-only, hash-chained audit log of actions.

Each line is a JSON object with the previous line's hash, so editing or
deleting a line breaks the chain (``shield actions log --verify``). Email
bodies are not written here; the log records what happened, to whom and
when, with the proposal's content hash.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from shield.core.paths import get_config_dir

_lock = threading.Lock()
_GENESIS = "0" * 64


def audit_path() -> Path:
    return get_config_dir() / "logs" / "actions.jsonl"


def _digest(entry: Dict[str, Any]) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(
        json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _last_hash(path: Path) -> str:
    if not path.exists():
        return _GENESIS
    last = ""
    with path.open("rb") as handle:
        for line in handle:
            if line.strip():
                last = line.decode("utf-8", "replace")
    if not last:
        return _GENESIS
    try:
        return str(json.loads(last).get("hash") or _GENESIS)
    except json.JSONDecodeError:
        return _GENESIS


def record(
    action_id: str,
    event: str,
    actor: str,
    details: Optional[Dict[str, Any]] = None,
    path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Append one event (proposed, approved, done, failed, ...)."""
    path = path or audit_path()
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        entry: Dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "action": action_id,
            "event": event,
            "actor": actor,
            "details": details or {},
            "prev": _last_hash(path),
        }
        entry["hash"] = _digest(entry)
        new_file = not path.exists()
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        if new_file:
            os.chmod(path, 0o600)
    return entry


def read(path: Optional[Path] = None, limit: int = 0) -> List[Dict[str, Any]]:
    path = path or audit_path()
    if not path.exists():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                entries.append({"event": "unreadable line"})
    return entries[-limit:] if limit else entries


def verify(path: Optional[Path] = None) -> Tuple[bool, str]:
    """Check the hash chain. Returns (ok, explanation)."""
    entries = read(path)
    previous = _GENESIS
    for number, entry in enumerate(entries, start=1):
        if entry.get("prev") != previous or entry.get("hash") != _digest(entry):
            return False, f"The log was changed or damaged at entry {number}."
        previous = entry["hash"]
    return True, f"{len(entries)} entries, chain intact."
