"""A local record of how each request was handled.

One JSON line per request in ``~/.shield/logs/router.jsonl`` (mode 0600, on
this Mac only): the intent the router chose, the tier that actually
answered, how long it took and which model (if any) ran. It shows where
time goes, which requests still reach the model, and which of those could
become new intents (``shield router misses``).
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

_LOCK = threading.Lock()
_MAX_BYTES = 2 * 1024 * 1024


def path() -> Path:
    from shield.core.paths import get_config_dir

    return get_config_dir() / "logs" / "router.jsonl"


def _settings() -> tuple[bool, bool]:
    try:
        from shield.core.config import load_config

        cfg = load_config().router
        return bool(cfg.trace), bool(cfg.trace_text)
    except Exception:  # noqa: BLE001
        return True, True


def record(
    *,
    source: str,
    text: str,
    route: Any,
    answered_by: str,
    ms: float,
    model: str = "",
    turns: int = 0,
    tools: Optional[List[str]] = None,
) -> None:
    """Write one line. Never raises: the trace must not break answering."""
    enabled, with_text = _settings()
    if not enabled:
        return
    try:
        tier = (
            0 if answered_by.startswith("fast_path")
            else 2 if answered_by == "model"
            else None  # not answered (e.g. the Shortcut said "ask in the app")
        )
        entry: Dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "source": source,
            "intent": getattr(route, "intent", "") or "",
            "routed_tier": getattr(route, "tier", None),
            "answered_by": answered_by,
            "tier": tier,
            "ms": round(ms, 1),
        }
        if model:
            entry["model"] = model
        if turns:
            entry["turns"] = turns
        if tools:
            entry["tools"] = tools[:12]
        # Heat and power at the time (a cached reading, refreshed at most
        # once a minute), to see how heat affects answer times.
        from shield.core.workload import read_heat

        heat = read_heat()
        if heat.as_dict():
            entry["heat"] = heat.as_dict()
        if with_text:
            entry["text"] = (text or "")[:300]
        target = path()
        target.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK:
            if target.exists() and target.stat().st_size > _MAX_BYTES:
                target.replace(target.with_suffix(".jsonl.1"))
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass


def read(limit: int = 1000) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for p in (path().with_suffix(".jsonl.1"), path()):
        try:
            lines = p.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                entries.append(json.loads(line))
            except ValueError:
                continue
    return entries[-limit:]
