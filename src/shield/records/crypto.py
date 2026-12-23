# ruff: noqa: E501
"""Field encryption for the records database, with the master key
(``shield.security.master_key``). Numbers and notes are AES-256-GCM
encrypted, bound to their row and field, so a ciphertext moved to another
row won't open.
"""

from __future__ import annotations

import base64
import os
from pathlib import Path

from shield.security import master_key

_cache = master_key._cache  # tests clear it


def key_location(folder: Path) -> str:  # noqa: ARG001 - one key for everything now
    return master_key.location()


def encrypt(folder: Path, plain: str, context: str) -> str:  # noqa: ARG001
    if not plain:
        return ""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    sealed = AESGCM(master_key.get()).encrypt(nonce, plain.encode("utf-8"), context.encode("utf-8"))
    return "v1:" + base64.b64encode(nonce + sealed).decode()


def decrypt(folder: Path, sealed: str, context: str) -> str:  # noqa: ARG001
    if not sealed:
        return ""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not sealed.startswith("v1:"):
        raise ValueError("Unknown records encryption format.")
    raw = base64.b64decode(sealed[3:])
    return AESGCM(master_key.get(create=False)).decrypt(raw[:12], raw[12:], context.encode("utf-8")).decode("utf-8")
