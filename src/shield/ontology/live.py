# ruff: noqa: E501
"""Keep the about-me table in step with ~/.shield/about-me.toml.

Edit and save the file; nothing else to run. Before Sam answers a question
about your people (and every 30 seconds in the server, for reminders), the
file is compared with what was last loaded. A changed file is checked on a
scratch copy first: if it's fine it replaces the old version; if it has a
mistake, the old version stays in use, the mistake is kept for
`shield about status`, and your phone gets one notification for that
version of the file.

It also notes the questions about your people that the table couldn't
answer ("I don't have Maya's doctor yet"), so `shield about gaps` can say
what's worth adding next. Everything stays in ~/.shield on this Mac.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

CHECK_EVERY_SECONDS = 3.0
# Bumped when an import records something new (2: each entry's line and
# who wrote it), so a file loaded by older code is loaded again once.
IMPORT_FORMAT = 2

_LOCK = threading.Lock()
_last_check = 0.0
_last_stat: Optional[tuple] = None


def _run_dir() -> Path:
    from shield.core.paths import get_config_dir

    return get_config_dir() / "run"


def state_path() -> Path:
    return _run_dir() / "about-me.state.json"


def gaps_path() -> Path:
    from shield.core.paths import get_config_dir

    return get_config_dir() / "logs" / "about-gaps.jsonl"


def read_state() -> Dict[str, Any]:
    try:
        return dict(json.loads(state_path().read_text()))
    except (OSError, ValueError):
        return {}


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)


def _write_state(state: Dict[str, Any]) -> None:
    _write_private(state_path(), json.dumps(state, indent=2))


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@contextlib.contextmanager
def _file_lock():  # noqa: ANN202 - the CLI and the server may both reload
    path = _run_dir() / "about-me.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX)
        except ImportError:  # pragma: no cover - not on macOS/Linux
            pass
        yield
    finally:
        os.close(fd)


def mark_loaded(data: bytes) -> None:
    """Record that this version of the file is the one in the table."""
    state = read_state()
    state.update({"loaded": _digest(data), "loaded_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "format": IMPORT_FORMAT})
    state.pop("error_for", None)
    state.pop("errors", None)
    _write_state(state)


def refresh(*, force: bool = False, notify: bool = True) -> str:
    """Load about-me.toml if it changed. Returns "missing", "current",
    "loaded" or "error". Cheap when nothing changed (a stat call, at most
    every few seconds). Never raises."""
    global _last_check, _last_stat
    try:
        from shield.ontology import aboutfile

        path = aboutfile.current_path()
        with _LOCK:
            now = time.monotonic()
            if not force and now - _last_check < CHECK_EVERY_SECONDS:
                return "current"
            _last_check = now
            try:
                st = path.stat()
            except FileNotFoundError:
                return "missing"
            stat = (st.st_mtime_ns, st.st_size)
            if not force and stat == _last_stat:
                return "current"
            with _file_lock():
                status = _reload(path, notify)
            if status != "error":
                _last_stat = stat
            else:
                _last_stat = stat  # don't retry a broken file until it changes
            return status
    except Exception:  # noqa: BLE001 - answering must never fail because of this
        logger.exception("about-me reload failed")
        return "error"


def _reload(path: Path, notify: bool) -> str:
    from shield.ontology import school_days
    from shield.ontology.importer import import_file

    data = path.read_bytes()
    digest = _digest(data)
    state = read_state()
    if state.get("loaded") == digest and state.get("format") == IMPORT_FORMAT and _table_filled():
        return "current"
    tried = _attempt_key(data)
    if state.get("error_for") == tried:
        return "error"  # this exact file already failed with this vocabulary and code
    # Changed, or marked loaded while the table is empty (a new or replaced
    # ontology.db): load it.
    result = import_file(path)
    if result.errors:
        state.update({"error_for": tried, "errors": result.errors[:10],
                      "error_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
        _write_state(state)
        logger.warning("about-me.toml not loaded (the previous version stays in use): %s", result.errors[0])
        if notify:
            _notify_mistake(result.errors)
        return "error"
    mark_loaded(data)
    school_days.clear_cache()
    logger.info("about-me.toml reloaded: %d people/places, %d facts, %d responsibilities",
                result.entities, result.facts, result.responsibilities)
    return "loaded"


def _attempt_key(data: bytes) -> str:
    """The file together with the vocabulary and SHIELD's code: a version
    that failed is tried again once any of them changes (a new word added,
    or a git pull that taught SHIELD the word)."""
    from shield.core.code_version import fingerprint
    from shield.core.paths import get_config_dir

    parts = [data]
    for path in (Path(__file__).with_name("vocabulary.toml"), get_config_dir() / "vocabulary.toml"):
        try:
            parts.append(path.read_bytes())
        except OSError:
            parts.append(b"")
    parts.append(fingerprint().encode())
    return _digest(b"\0".join(parts))


def _table_filled() -> bool:
    try:
        from shield.ontology.store import get_store

        return bool(get_store().entities())
    except Exception:  # noqa: BLE001
        return True  # can't tell: don't reload over and over


def _notify_mistake(errors: List[str]) -> None:
    try:
        from shield.push import devices
        from shield.push.notify import _in_background, send_all

        if not devices.devices():
            return
        message = {
            "title": "about-me.toml has a mistake",
            "body": f"{errors[0][:160]} The previous version is still in use. Run shield about check.",
            "url": "/",
            "tag": "about-me",
        }
        _in_background(lambda: send_all(message, topic="about"))
    except Exception:  # noqa: BLE001
        logger.debug("about-me notification failed", exc_info=True)


# -- gaps: questions the table couldn't answer -----------------------------------


def note_gap(question: str, who: str, attribute: str) -> None:
    entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "question": question[:200], "who": who, "attribute": attribute}
    try:
        path = gaps_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        line = json.dumps(entry)
        from shield.ontology import aboutfile

        if aboutfile.encrypted():  # the questions name people: encrypted like about-me
            import base64

            from shield.security import master_key

            line = "enc:" + base64.b64encode(master_key.seal(line.encode("utf-8"), "gaps")).decode()
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:  # noqa: BLE001 - noting a gap must never break an answer
        logger.debug("gap note failed", exc_info=True)


def gaps(limit: int = 500) -> List[Dict[str, Any]]:
    """Unanswered questions, grouped: most asked first. Ones the file now
    answers are dropped."""
    try:
        lines = gaps_path().read_text(encoding="utf-8").splitlines()[-limit:]
    except OSError:
        return []
    from shield.ontology.store import get_store

    store = get_store()
    grouped: Dict[tuple, Dict[str, Any]] = {}
    for line in lines:
        try:
            if line.startswith("enc:"):
                import base64

                from shield.security import master_key

                line = master_key.open_sealed(base64.b64decode(line[4:]), "gaps").decode("utf-8")
            entry = json.loads(line)
        except Exception:  # noqa: BLE001 - skip a line that can't be read
            continue
        key = (entry.get("who", ""), entry.get("attribute", ""))
        group = grouped.setdefault(key, {"who": key[0], "attribute": key[1], "count": 0, "examples": [], "last": ""})
        group["count"] += 1
        group["last"] = entry.get("ts", "")
        if entry.get("question") and entry["question"] not in group["examples"]:
            group["examples"] = (group["examples"] + [entry["question"]])[-3:]
    out = []
    for group in grouped.values():
        person = store.resolve(group["who"]) if group["who"] else None
        if person is not None and group["attribute"] and store.facts(person, group["attribute"]):
            continue  # answered now
        out.append(group)
    return sorted(out, key=lambda g: (-g["count"], g["last"]))
