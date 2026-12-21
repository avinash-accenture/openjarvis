# ruff: noqa: E501
"""Is the running server on the code you last pulled?

`git pull` changes the files, but a server that's already running keeps
the code it started with until it restarts. The server records a
fingerprint of its code when it starts (newest change time of SHIELD's
own files); `shield health` and `shield router explain` compare it with
the files now on disk and say when a restart is needed.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Optional

_SUFFIXES = (".py", ".toml", ".sql")


def fingerprint() -> str:
    """The newest change time of SHIELD's own code files."""
    root = Path(__file__).resolve().parent.parent  # the shield package
    newest = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in ("__pycache__", "static", "node_modules")]
        for name in filenames:
            if name.endswith(_SUFFIXES):
                try:
                    newest = max(newest, os.stat(os.path.join(dirpath, name)).st_mtime_ns)
                except OSError:
                    pass
    return str(newest)


def _path() -> Path:
    from shield.core.paths import get_config_dir

    return get_config_dir() / "run" / "server-code.json"


def record_server_start() -> None:
    """Called once by `shield serve` as it starts."""
    try:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump({"pid": os.getpid(), "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                       "code": fingerprint()}, fh)
    except OSError:
        pass


def restart_hint() -> str:
    if sys.platform == "darwin":
        from shield.cli.remote_cmd import SERVER_LABEL

        return f"launchctl kickstart -k gui/$(id -u)/{SERVER_LABEL}"
    return "shield restart"


def stale_server() -> Optional[str]:
    """A sentence when the running server started before the code on disk
    last changed; None when it's current (or not known)."""
    try:
        recorded = json.loads(_path().read_text())
    except (OSError, ValueError):
        return None
    pid = int(recorded.get("pid") or 0)
    try:
        os.kill(pid, 0)  # still running?
    except (OSError, ValueError):
        return None
    if str(recorded.get("code")) == fingerprint():
        return None
    return (f"The SHIELD server (started {recorded.get('started', '?')}) is running older code than "
            f"the files you pulled. Restart it: {restart_hint()}")
