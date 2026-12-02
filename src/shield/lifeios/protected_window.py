"""Life IOS protected window (05:00-07:00 by default), read from cos-config.json.

The window is defined in Life IOS's ``cos-config.json`` (``protected_windows``)
and is not copied here, so there is one place to change it.

The integration is opt-in: it is on only when ``LIFEIOS_COS_CONFIG`` names the
config file (the ``lshield`` launcher sets it). When it is on and the file
cannot be read, the window is treated as active (fail closed), because Life IOS
enforces the window as a hard rule.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ENV_VAR = "LIFEIOS_COS_CONFIG"
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass(frozen=True)
class WindowStatus:
    active: bool
    reason: str = ""


def config_path() -> Optional[Path]:
    """Path to cos-config.json, or None when the integration is off."""
    raw = os.environ.get(ENV_VAR, "").strip()
    return Path(raw).expanduser() if raw else None


def enabled() -> bool:
    return config_path() is not None


def _inside(window: dict, now: Optional[datetime]) -> bool:
    tz = ZoneInfo(window.get("timezone") or "UTC")
    local = (now or datetime.now(tz)).astimezone(tz)
    start = time.fromisoformat(window["start"])
    end = time.fromisoformat(window["end"])
    cur = local.time()
    if start < end:
        day = local.weekday()
        inside = start <= cur < end
    else:  # crosses midnight: the part after midnight belongs to the previous day
        inside = cur >= start or cur < end
        day = local.weekday() if cur >= start else (local.weekday() - 1) % 7
    days = [d.lower()[:3] for d in window.get("days") or _DAYS]
    return inside and _DAYS[day] in days


def status(now: Optional[datetime] = None) -> WindowStatus:
    """Whether a protected window is active now, and why."""
    path = config_path()
    if path is None:
        return WindowStatus(False)
    try:
        windows = (
            json.loads(path.read_text(encoding="utf-8")).get("protected_windows") or []
        )
    except (OSError, ValueError, AttributeError) as exc:
        return WindowStatus(
            True, f"cannot read {path} ({exc.__class__.__name__}); failing closed"
        )
    for window in windows:
        try:
            if _inside(window, now):
                label = window.get("label") or "protected window"
                tz = window.get("timezone", "UTC")
                span = f"{window['start']}-{window['end']}"
                return WindowStatus(True, f"{label} {span} {tz}")
        except (KeyError, TypeError, ValueError, ZoneInfoNotFoundError) as exc:
            return WindowStatus(
                True, f"invalid protected_windows entry ({exc}); failing closed"
            )
    return WindowStatus(False)


def active(now: Optional[datetime] = None) -> bool:
    return status(now).active
