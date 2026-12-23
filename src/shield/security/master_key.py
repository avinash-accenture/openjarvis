# ruff: noqa: E501
"""The master key: one 256-bit key for everything SHIELD encrypts at rest
(records numbers and notes, about-me, backups).

Where it lives on a device (the device only remembers it):

- macOS: the login Keychain, item "SHIELD records" (local, not iCloud);
- elsewhere: the system keyring if the ``keyring`` package is installed
  (Windows Credential Manager, Linux Secret Service);
- otherwise a file, ``$SHIELD_HOME/master.key``, mode 600.

The **recovery code** is the same key written out for a person (base32 in
groups of 4, with a checksum). Keep it on paper or in a password manager:
on a new or repaired machine, ``shield keys restore`` puts it back and every
encrypted file opens again. Without the code and without any device that
remembers the key, encrypted data can't be recovered by anyone.
"""

from __future__ import annotations

import base64
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

SERVICE = "SHIELD records"  # kept from the first version, so existing keys still work
ACCOUNT = "records-key"
_cache: dict = {}


class KeyError_(RuntimeError):
    pass


def _home() -> Path:
    from shield.core.paths import get_config_dir

    return get_config_dir()


def _keyfile() -> Optional[Path]:
    env = os.environ.get("SHIELD_KEYFILE") or os.environ.get("SHIELD_RECORDS_KEYFILE")
    return Path(env) if env else None


def _security() -> Optional[str]:
    if sys.platform != "darwin" or _keyfile():
        return None
    return shutil.which("security")


def _keyring():  # noqa: ANN202
    if _keyfile() or _security():
        return None
    try:
        import keyring  # type: ignore[import-not-found]
        from keyring.backends import fail  # type: ignore[import-not-found]

        return None if isinstance(keyring.get_keyring(), fail.Keyring) else keyring
    except Exception:  # noqa: BLE001
        return None


def location() -> str:
    if _security():
        return f'macOS login Keychain ("{SERVICE}", this Mac only)'
    if _keyring():
        return f'system keyring ("{SERVICE}")'
    return f"{_keyfile() or _home() / 'master.key'} (file, mode 600)"


def _read() -> Optional[bytes]:
    security, ring = _security(), _keyring()
    if security:
        found = subprocess.run([security, "find-generic-password", "-s", SERVICE, "-a", ACCOUNT, "-w"],
                               capture_output=True, text=True)
        value = found.stdout.strip() if found.returncode == 0 else ""
    elif ring:
        value = ring.get_password(SERVICE, ACCOUNT) or ""
    else:
        path = _keyfile() or _home() / "master.key"
        legacy = Path(os.environ.get("SHIELD_RECORDS_DIR", "") or _home() / "records") / "key"
        value = path.read_text().strip() if path.exists() else (legacy.read_text().strip() if legacy.exists() else "")
    return base64.b64decode(value) if value else None


def _write(key: bytes) -> None:
    value = base64.b64encode(key).decode()
    security, ring = _security(), _keyring()
    if security:
        subprocess.run([security, "add-generic-password", "-s", SERVICE, "-a", ACCOUNT, "-U", "-w", value],
                       check=True, capture_output=True)
    elif ring:
        ring.set_password(SERVICE, ACCOUNT, value)
    else:
        path = _keyfile() or _home() / "master.key"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(value)
        os.replace(tmp, path)
    _cache.clear()


def exists() -> bool:
    return _read() is not None


def get(create: bool = True) -> bytes:
    """The key; made (and remembered on this device) the first time if *create*."""
    where = location()
    if where in _cache:
        return _cache[where]
    key = _read()
    if key is None:
        if not create:
            raise KeyError_("No master key on this device. Restore it: shield keys restore")
        key = os.urandom(32)
        _write(key)
    if len(key) != 32:
        raise KeyError_(f"The key in {where} is not a 256-bit key.")
    _cache[where] = key
    return key


def fingerprint(key: Optional[bytes] = None) -> str:
    """Short id of the key (not the key): the same on every device that has it."""
    digest = hashlib.sha256(b"shield key fingerprint" + (key or get())).hexdigest()
    return f"{digest[:4]}-{digest[4:8]}".upper()


# -- recovery code ------------------------------------------------------------------------

def recovery_code(key: Optional[bytes] = None) -> str:
    key = key or get()
    body = base64.b32encode(key).decode().rstrip("=")  # 52 characters
    check = base64.b32encode(hashlib.sha256(key).digest()[:5]).decode()[:4]
    text = body + check
    return "-".join(text[i:i + 4] for i in range(0, len(text), 4))


def parse_recovery_code(code: str) -> bytes:
    text = "".join(ch for ch in code.upper() if ch.isalnum())
    text = text.replace("0", "O").replace("1", "I").replace("8", "B")  # common misreadings
    if len(text) != 56:
        raise ValueError(f"A recovery code has 56 letters and digits (14 groups of 4); this has {len(text)}.")
    body, check = text[:52], text[52:]
    try:
        key = base64.b32decode(body + "====")
    except Exception:  # noqa: BLE001
        raise ValueError("That isn't a valid recovery code (unexpected characters).") from None
    if base64.b32encode(hashlib.sha256(key).digest()[:5]).decode()[:4] != check:
        raise ValueError("That recovery code has a typo (its checksum doesn't match).")
    return key


def restore(code: str, *, replace: bool = False) -> bytes:
    """Put a key back on this device from its recovery code."""
    key = parse_recovery_code(code)
    current = _read()
    if current is not None and current != key and not replace:
        raise KeyError_(f"This device already has a different key ({fingerprint(current)}). Anything it "
                        "encrypted would stop opening. If you're sure, use --replace.")
    _write(key)
    return key


# -- encrypting small things --------------------------------------------------------------

def seal(plain: bytes, context: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    return b"SHK1" + nonce + AESGCM(get()).encrypt(nonce, plain, context.encode("utf-8"))


def open_sealed(sealed: bytes, context: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not sealed.startswith(b"SHK1"):
        raise ValueError("Not a SHIELD-encrypted file.")
    try:
        return AESGCM(get(create=False)).decrypt(sealed[4:16], sealed[16:], context.encode("utf-8"))
    except KeyError_:
        raise
    except Exception:  # noqa: BLE001
        raise KeyError_(f"Can't decrypt with this device's key ({fingerprint()}). "
                        "If it came from another device, restore that key: shield keys restore") from None
