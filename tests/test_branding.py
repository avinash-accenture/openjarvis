"""The project is SHIELD; the original name appears only in LICENSE and NOTICE."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {"LICENSE", "NOTICE"}
# Built from parts so this file does not match itself.
OLD = re.compile(
    "(?i:jar" + "vis)" + "|" + r"\bO" + "J(_|\\b)" + "|" + r"\bo" + "j[-_]"
)
# Minified bundles and lockfile hashes contain short random identifiers.
SKIP_PREFIXES = ("src/shield/server/static/",)
SKIP_SUFFIXES = (".lock", "package-lock.json", "package-lock.json.backup.json")


def test_old_name_is_gone() -> None:
    files = (
        subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
        )
        .stdout.decode()
        .split("\0")
    )
    offenders = []
    for name in filter(None, files):
        if name in ALLOWED or OLD.search(name):
            offenders += [name] if name not in ALLOWED else []
            continue
        path = ROOT / name
        if name.startswith(SKIP_PREFIXES) or name.endswith(SKIP_SUFFIXES):
            continue
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue
        if OLD.search(data.decode("utf-8", "ignore")):
            offenders.append(name)
    assert offenders == []
