# ruff: noqa: E501
"""Your requests first; background model work waits its turn.

Ollama runs one request at a time on this Mac (``OLLAMA_NUM_PARALLEL=1``),
so a background job (the scheduled briefing, memory extraction after a
chat) can hold the model while you wait. This module gives every model call
a priority:

- **Interactive** (the default): anything you asked for. While one runs,
  and for a short while after, it leaves a marker in ``~/.shield/run/``.
- **Background**: code inside ``with background("label"):``. Before each
  model call it waits while you're using Sam (any process's marker), while
  the Mac is hot (macOS is limiting CPU speed), or while it's on battery.

Waiting for heat or battery is capped (``workload.max_wait_minutes`` per
job), so the briefing is late rather than missing. A call that is already
running is never interrupted; the next background call waits.

Nothing here leaves the Mac: the heat reading comes from ``pmset``.
"""

from __future__ import annotations

import contextlib
import contextvars
import itertools
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

logger = logging.getLogger(__name__)

# An interactive request counts as "in use" while it runs (up to STALE
# seconds, in case a process died mid-call) and for GRACE seconds after, so
# a multi-step answer (model, tool, model) isn't interleaved with background
# work between its steps.
GRACE_SECONDS = 30.0
STALE_SECONDS = 600.0
POLL_SECONDS = 2.0
HEAT_CACHE_SECONDS = 60.0


@dataclass
class _Job:
    label: str
    waited: float = 0.0  # seconds spent waiting for heat or battery


_JOB: contextvars.ContextVar[Optional[_Job]] = contextvars.ContextVar(
    "shield_background_job", default=None
)
_COUNTER = itertools.count()
_LOG_LOCK = threading.Lock()


def run_dir() -> Path:
    from shield.core.paths import get_config_dir

    return get_config_dir() / "run" / "interactive"


def log_path() -> Path:
    from shield.core.paths import get_config_dir

    return get_config_dir() / "logs" / "workload.jsonl"


# ---------------------------------------------------------------- settings


@dataclass
class Settings:
    pause_when_hot: bool = True
    pause_on_battery: bool = True
    max_wait_minutes: float = 20.0


def settings() -> Settings:
    try:
        from shield.core.config import load_config

        cfg = load_config().workload
        return Settings(
            pause_when_hot=bool(cfg.pause_when_hot),
            pause_on_battery=bool(cfg.pause_on_battery),
            max_wait_minutes=float(cfg.max_wait_minutes),
        )
    except Exception:  # noqa: BLE001 - defaults if the config can't be read
        return Settings()


# ------------------------------------------------------------- background


@contextlib.contextmanager
def background(label: str) -> Iterator[None]:
    """Mark the model calls inside as background work."""
    token = _JOB.set(_Job(label))
    try:
        yield
    finally:
        _JOB.reset(token)


def current_job() -> Optional[str]:
    job = _JOB.get()
    return job.label if job else None


# ------------------------------------------------------------ interactive


@contextlib.contextmanager
def interactive_call() -> Iterator[None]:
    """Leave a marker while an interactive model call runs."""
    marker: Optional[Path] = None
    try:
        folder = run_dir()
        folder.mkdir(parents=True, exist_ok=True)
        marker = folder / f"{os.getpid()}-{threading.get_ident()}-{next(_COUNTER)}"
        marker.write_text("active")
    except OSError:
        marker = None  # a full disk must not stop you getting an answer
    try:
        yield
    finally:
        if marker is not None:
            try:
                marker.write_text("done")  # also refreshes the time
            except OSError:
                pass


def interactive_busy(now: Optional[float] = None) -> int:
    """How many interactive requests are running or just finished."""
    now = time.time() if now is None else now
    busy = 0
    try:
        markers = list(run_dir().iterdir())
    except OSError:
        return 0
    for marker in markers:
        try:
            age = now - marker.stat().st_mtime
            state = marker.read_text()
        except OSError:
            continue
        limit = STALE_SECONDS if state == "active" else GRACE_SECONDS
        if age <= limit:
            busy += 1
        else:
            with contextlib.suppress(OSError):
                marker.unlink()
    return busy


# ------------------------------------------------------------------ heat


@dataclass
class Heat:
    """What macOS says about temperature and power. None = unknown."""

    cpu_limit: Optional[int] = None  # percent of full speed macOS allows
    on_battery: Optional[bool] = None
    checked: float = field(default_factory=time.time)

    @property
    def hot(self) -> bool:
        return self.cpu_limit is not None and self.cpu_limit < 100

    def describe(self) -> str:
        parts = []
        if self.cpu_limit is None:
            parts.append("heat unknown")
        elif self.hot:
            parts.append(f"hot: macOS limits the CPU to {self.cpu_limit}%")
        else:
            parts.append("cool: CPU at full speed")
        if self.on_battery is True:
            parts.append("on battery")
        elif self.on_battery is False:
            parts.append("on power")
        return ", ".join(parts)

    def as_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        if self.cpu_limit is not None:
            out["cpu_limit"] = self.cpu_limit
        if self.on_battery is not None:
            out["battery"] = self.on_battery
        return out


_HEAT_LOCK = threading.Lock()
_HEAT: Optional[Heat] = None


def _pmset(*args: str) -> str:
    try:
        done = subprocess.run(
            ["pmset", "-g", *args], capture_output=True, text=True, timeout=5, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout or ""


def parse_therm(text: str) -> Optional[int]:
    match = re.search(r"CPU_Speed_Limit\s*=\s*(\d+)", text)
    return int(match.group(1)) if match else None


def parse_batt(text: str) -> Optional[bool]:
    match = re.search(r"drawing from '([^']+)'", text)
    if not match:
        return None
    return match.group(1).lower().startswith("battery")


def read_heat(*, max_age: float = HEAT_CACHE_SECONDS, reader: Callable[..., str] = _pmset) -> Heat:
    """The current reading, at most ``max_age`` seconds old."""
    global _HEAT
    with _HEAT_LOCK:
        if _HEAT is not None and time.time() - _HEAT.checked < max_age:
            return _HEAT
        if sys.platform != "darwin" and reader is _pmset:
            _HEAT = Heat()
        else:
            _HEAT = Heat(cpu_limit=parse_therm(reader("therm")), on_battery=parse_batt(reader("batt")))
        return _HEAT


def cached_heat() -> Optional[Heat]:
    """The last reading, without running pmset (for the trace)."""
    return _HEAT


# ------------------------------------------------------------- the queue


def reasons_to_wait(
    *, cfg: Optional[Settings] = None, heat: Optional[Heat] = None, include_heat: bool = True
) -> List[str]:
    cfg = cfg or settings()
    found = []
    busy = interactive_busy()
    if busy:
        found.append("you're using Sam")
    if include_heat:
        heat = heat or read_heat()
        if cfg.pause_when_hot and heat.hot:
            found.append(f"the Mac is hot (CPU limited to {heat.cpu_limit}%)")
        if cfg.pause_on_battery and heat.on_battery:
            found.append("the Mac is on battery")
    return found


def wait_turn(
    *,
    cfg: Optional[Settings] = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> float:
    """Block a background model call until it may run. Returns seconds waited.

    Interactive calls return at once. Background calls wait while you're
    using Sam (always), and while the Mac is hot or on battery until the
    job's waiting allowance is used up.
    """
    job = _JOB.get()
    if job is None:
        return 0.0
    cfg = cfg or settings()
    allowance = max(0.0, cfg.max_wait_minutes * 60)
    started = clock()
    seen: List[str] = []
    # Your requests always go first, but a job is never held forever: a
    # stuck marker is cleared after STALE_SECONDS.
    while True:
        heat_allowed = job.waited < allowance
        found = reasons_to_wait(cfg=cfg, include_heat=heat_allowed)
        if not found:
            break
        if clock() - started > STALE_SECONDS:
            break
        for reason in found:
            if reason not in seen:
                seen.append(reason)
        sleep(POLL_SECONDS)
        if any(not r.startswith("you're") for r in found):
            job.waited += POLL_SECONDS
    waited = clock() - started
    if seen:
        _log({"job": job.label, "waited_s": round(waited, 1), "because": seen,
              "allowance_left_s": round(max(0.0, allowance - job.waited))})
    return waited


async def await_turn(cfg: Optional[Settings] = None) -> float:
    """``wait_turn`` for async code: waits without blocking the event loop."""
    import asyncio

    if _JOB.get() is None:
        return 0.0
    return await asyncio.to_thread(wait_turn, cfg=cfg)


@contextlib.contextmanager
def model_call() -> Iterator[None]:
    """Wrap one synchronous model call: background waits, interactive marks."""
    if _JOB.get() is not None:
        wait_turn()
        yield
    else:
        with interactive_call():
            yield


# -------------------------------------------------------------------- log


def _log(entry: Dict[str, Any]) -> None:
    entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **entry}
    try:
        target = log_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        with _LOG_LOCK:
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry) + "\n")
    except OSError:
        logger.debug("workload log write failed", exc_info=True)
    logger.info("Background %s waited %.0fs: %s", entry.get("job"), entry.get("waited_s", 0),
                ", ".join(entry.get("because", [])))


def read_log(limit: int = 20) -> List[Dict[str, Any]]:
    try:
        lines = log_path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines[-limit:]:
        with contextlib.suppress(ValueError):
            out.append(json.loads(line))
    return out


def _reset_for_tests() -> None:
    global _HEAT
    _HEAT = None


@contextlib.asynccontextmanager
async def model_call_async():  # type: ignore[no-untyped-def]
    """``model_call`` for streaming calls."""
    if _JOB.get() is not None:
        await await_turn()
        yield
    else:
        with interactive_call():
            yield
