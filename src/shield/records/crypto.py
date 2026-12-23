# ruff: noqa: E501
"""Field encryption for the records database.

Document numbers and notes are encrypted with AES-256-GCM before they're
written. The key lives in the macOS login Keychain ("SHIELD records"), so a
copy of records.db alone (a backup, a stray sync) can't be read. Where there
is no Keychain (Linux, tests), the key is a file next to the database,
mode 600, and ``key_location()`` says so.
"""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

SERVICE = "SHIELD records"
ACCOUNT = "records-key"
_cache: dict = {}


def _keychain() -> Optional[str]:
    if sys.platform != "darwin" or os.environ.get("SHIELD_RECORDS_KEYFILE"):
        return None
    return shutil.which("security")


def _keyfile(folder: Path) -> Path:
    return Path(os.environ.get("SHIELD_RECORDS_KEYFILE") or folder / "key")


def key_location(folder: Path) -> str:
    return f'macOS Keychain ("{SERVICE}")' if _keychain() else f"{_keyfile(folder)} (mode 600)"


def _load_key(folder: Path) -> bytes:
    where = key_location(folder)
    if where in _cache:
        return _cache[where]
    security = _keychain()
    if security:
        found = subprocess.run([security, "find-generic-password", "-s", SERVICE, "-a", ACCOUNT, "-w"],
                               capture_output=True, text=True)
        if found.returncode == 0 and found.stdout.strip():
            key = base64.b64decode(found.stdout.strip())
        else:
            key = os.urandom(32)
            subprocess.run([security, "add-generic-password", "-s", SERVICE, "-a", ACCOUNT, "-U",
                            "-w", base64.b64encode(key).decode()], check=True, capture_output=True)
    else:
        path = _keyfile(folder)
        if path.exists():
            key = base64.b64decode(path.read_text().strip())
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            key = os.urandom(32)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(base64.b64encode(key).decode())
    if len(key) != 32:
        raise RuntimeError(f"The records key in {where} is not a 256-bit key.")
    _cache[where] = key
    return key


def encrypt(folder: Path, plain: str, context: str) -> str:
    if not plain:
        return ""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    sealed = AESGCM(_load_key(folder)).encrypt(nonce, plain.encode("utf-8"), context.encode("utf-8"))
    return "v1:" + base64.b64encode(nonce + sealed).decode()


def decrypt(folder: Path, sealed: str, context: str) -> str:
    if not sealed:
        return ""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not sealed.startswith("v1:"):
        raise ValueError("Unknown records encryption format.")
    raw = base64.b64decode(sealed[3:])
    return AESGCM(_load_key(folder)).decrypt(raw[:12], raw[12:], context.encode("utf-8")).decode("utf-8")
