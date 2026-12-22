# ruff: noqa: E501
"""Web Push without third-party push libraries: VAPID (RFC 8292) and
aes128gcm message encryption (RFC 8291 / RFC 8188)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import struct
import time
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlsplit

#: Push services SHIELD may send to (host, or "." + domain suffix).
PUSH_HOSTS = (
    "web.push.apple.com",  # Safari / iPhone home-screen apps
    "fcm.googleapis.com",  # Chrome, Edge on Android
    "updates.push.services.mozilla.com",  # Firefox
    ".notify.windows.com",  # Edge on Windows
)


class PushError(RuntimeError):
    pass


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def unb64url(text: str) -> bytes:
    text = text.strip()
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def allowed_endpoint(endpoint: str) -> bool:
    try:
        parts = urlsplit(endpoint)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host or parts.username or parts.password:
        return False
    if parts.port not in (None, 443):
        return False
    return any(host == h or (h.startswith(".") and host.endswith(h)) for h in PUSH_HOSTS)


def _crypto():
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:  # pragma: no cover - dependency missing
        raise PushError(
            "Notifications need the 'cryptography' package. On the Mac run: "
            "cd ~/SHIELD && uv sync --extra server"
        ) from exc
    return ec, hashes, serialization, decode_dss_signature, AESGCM


def new_private_key():
    ec, *_ = _crypto()
    return ec.generate_private_key(ec.SECP256R1())


def public_bytes(private_key) -> bytes:
    _, _, serialization, _, _ = _crypto()
    return private_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )


def _hmac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def encrypt(
    plaintext: bytes,
    p256dh: bytes,
    auth: bytes,
    *,
    sender_key=None,
    salt: Optional[bytes] = None,
) -> bytes:
    """The aes128gcm body for one push message (RFC 8291, single record)."""
    ec, _, _, _, AESGCM = _crypto()
    if len(p256dh) != 65 or len(auth) != 16:
        raise PushError("The device's notification keys are not valid.")
    if len(plaintext) > 3800:
        raise PushError("Notification is too long.")
    sender_key = sender_key or ec.generate_private_key(ec.SECP256R1())
    salt = salt or os.urandom(16)
    device_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), p256dh)
    shared = sender_key.exchange(ec.ECDH(), device_key)
    sender_pub = public_bytes(sender_key)
    prk_key = _hmac(auth, shared)
    ikm = _hmac(prk_key, b"WebPush: info\x00" + p256dh + sender_pub + b"\x01")
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]
    ciphertext = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
    header = salt + struct.pack("!IB", 4096, len(sender_pub)) + sender_pub
    return header + ciphertext


def vapid_header(endpoint: str, private_key, subject: str, *, now: Optional[float] = None) -> str:
    """``Authorization: vapid t=<jwt>, k=<public key>`` (RFC 8292)."""
    _, hashes, _, decode_dss_signature, _ = _crypto()
    ec = _crypto()[0]
    parts = urlsplit(endpoint)
    claims = {
        "aud": f"{parts.scheme}://{parts.netloc}",
        "exp": int((now or time.time()) + 12 * 3600),
        "sub": subject,
    }
    header = {"typ": "JWT", "alg": "ES256"}
    signing_input = (
        b64url(json.dumps(header, separators=(",", ":")).encode())
        + "."
        + b64url(json.dumps(claims, separators=(",", ":")).encode())
    )
    der = private_key.sign(signing_input.encode(), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    token = signing_input + "." + b64url(signature)
    return f"vapid t={token}, k={b64url(public_bytes(private_key))}"


def send(
    subscription: Dict[str, Any],
    message: Dict[str, Any],
    private_key,
    *,
    subject: str,
    ttl: int = 6 * 3600,
    urgency: str = "normal",
    topic: str = "",
    client: Any = None,
) -> Tuple[int, str]:
    """Send one message. Returns (HTTP status, reason). 404/410 mean the
    device has turned notifications off; forget it."""
    endpoint = str(subscription.get("endpoint") or "")
    if not allowed_endpoint(endpoint):
        raise PushError("That is not a known push service; nothing was sent.")
    keys = subscription.get("keys") or {}
    body = encrypt(
        json.dumps(message, ensure_ascii=False).encode("utf-8"),
        unb64url(str(keys.get("p256dh", ""))),
        unb64url(str(keys.get("auth", ""))),
    )
    headers = {
        "Authorization": vapid_header(endpoint, private_key, subject),
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(int(ttl)),
        "Urgency": urgency,
    }
    # No Topic header: Apple's service answers 400 BadWebPushTopic to it, and a
    # topic would let a newer push replace an undelivered one (two reminders
    # close together). *topic* only picks the setting that allows the push.
    del topic
    import httpx

    own = client is None
    client = client or httpx.Client(timeout=10.0, follow_redirects=False)
    from shield.security.egress import purpose

    try:
        with purpose("notification: encrypted end to end"):
            response = client.post(endpoint, content=body, headers=headers)
    except httpx.HTTPError as exc:
        return 0, f"{type(exc).__name__}: {exc}"
    finally:
        if own:
            client.close()
    return response.status_code, response.text[:200]
