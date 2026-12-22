# ruff: noqa: E501
"""Notifications: encryption, devices, triggers, and who may turn them on."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from types import SimpleNamespace

import httpx
import pytest

pytest.importorskip("cryptography")
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402

from shield.push import devices, notify, webpush  # noqa: E402

APPLE = "https://web.push.apple.com/QGuQyavXutnMH"


def _device():
    key = ec.generate_private_key(ec.SECP256R1())
    auth = os.urandom(16)
    sub = {"endpoint": APPLE, "keys": {"p256dh": webpush.b64url(webpush.public_bytes(key)), "auth": webpush.b64url(auth)}}
    return key, auth, sub


def _decrypt(body: bytes, key, auth: bytes) -> dict:
    """The device's side of RFC 8291."""
    salt, idlen = body[:16], body[20]
    sender = body[21 : 21 + idlen]
    shared = key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender))
    h = lambda k, d: hmac.new(k, d, hashlib.sha256).digest()  # noqa: E731
    ikm = h(h(auth, shared), b"WebPush: info\x00" + webpush.public_bytes(key) + sender + b"\x01")
    prk = h(salt, ikm)
    plain = AESGCM(h(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]).decrypt(
        h(prk, b"Content-Encoding: nonce\x00\x01")[:12], body[21 + idlen :], None
    )
    assert plain.endswith(b"\x02")
    return json.loads(plain[:-1])


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIELD_HOME", str(tmp_path))
    monkeypatch.setattr(notify, "_settings", lambda: SimpleNamespace(enabled=True, approvals=True, briefing=True, details=True, contact="mailto:shield@example.com"))
    return tmp_path


@pytest.mark.parametrize(
    "endpoint,ok",
    [
        (APPLE, True),
        ("https://fcm.googleapis.com/fcm/send/abc", True),
        ("https://db5p.notify.windows.com/w/?token=x", True),
        ("http://web.push.apple.com/x", False),
        ("https://web.push.apple.com.evil.com/x", False),
        ("https://127.0.0.1/x", False),
        ("https://user:pw@web.push.apple.com/x", False),
        ("https://web.push.apple.com:8443/x", False),
    ],
)
def test_only_known_push_services(endpoint, ok):
    assert webpush.allowed_endpoint(endpoint) is ok


def test_keys_and_devices_are_private_files(home):
    key = devices.public_key()
    assert len(webpush.unb64url(key)) == 65
    assert devices.public_key() == key  # made once
    _, _, sub = _device()
    shown = devices.add(sub, "iPhone")
    assert "keys" not in shown and shown["service"] == "web.push.apple.com"
    for name in ("vapid_private.pem", "devices.json"):
        assert (home / "push" / name).stat().st_mode & 0o777 == 0o600
    with pytest.raises(webpush.PushError):
        devices.add({"endpoint": "https://evil.example/x", "keys": sub["keys"]})
    assert devices.remove(shown["id"]) and devices.devices() == []


def test_message_is_encrypted_for_the_device(home, monkeypatch):
    key, auth, sub = _device()
    devices.add(sub, "iPhone")
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201)

    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler)))
    results = notify.send_all({"title": "Waiting for your approval", "body": "Add 'Dentist'"}, topic="approvals", urgency="high")
    assert results[0]["ok"]
    request = seen[0]
    assert str(request.url) == APPLE
    assert request.headers["Content-Encoding"] == "aes128gcm"
    assert request.headers["Urgency"] == "high"
    assert request.headers["Authorization"].startswith("vapid t=")
    assert "Topic" not in request.headers  # Apple answers 400 BadWebPushTopic
    assert b"Dentist" not in request.content  # the push service can't read it
    assert _decrypt(request.content, key, auth)["body"] == "Add 'Dentist'"


def test_gone_devices_are_forgotten(home, monkeypatch):
    _, _, sub = _device()
    devices.add(sub, "old iPhone")
    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(lambda r: httpx.Response(410))))
    notify.send_all({"title": "x", "body": "y"})
    assert devices.devices() == []


def test_new_approval_is_announced_only_if_still_waiting(home, monkeypatch):
    from shield.actions import store as store_mod

    _, _, sub = _device()
    devices.add(sub, "iPhone")
    sent = []
    monkeypatch.setattr(notify, "send_all", lambda message, **kw: sent.append(message))
    monkeypatch.setattr(notify, "APPROVAL_DELAY", 0.0)
    store = store_mod.ActionStore(home / "actions.db")
    monkeypatch.setattr(store_mod, "get_store", lambda: store)
    calls = []
    monkeypatch.setattr(notify, "_in_background", lambda fn, *args: calls.append((fn, args)))
    waiting = store.propose("calendar_create", {"title": "Dentist", "start": "2026-12-18T15:00"}, "Add 'Dentist' on Fri Dec 18, 3:00 PM")
    fn, args = calls[0]
    fn(*args)
    assert sent[0]["title"] == "Waiting for your approval"
    assert "Dentist" in sent[0]["body"] and sent[0]["url"] == "/actions"
    store.cancel(waiting.id)
    fn(*args)
    assert len(sent) == 1  # no longer waiting: nothing more


def test_no_details_on_the_lock_screen_when_turned_off():
    action = SimpleNamespace(id="a1", label="Email", summary="Email Priya: salary")
    assert "salary" not in notify.approval_message(action, details=False)["body"]


def test_briefing_messages():
    morning = "2026-12-14T06:30:00-05:00"
    ok = notify.briefing_message({"ok": True, "estimated_seconds": 150, "finished": morning}, True)
    assert ok["title"] == "Good morning"
    assert ok["body"] == "Your morning briefing is ready (about 2 min). Tap to listen."
    evening = notify.briefing_message({"ok": True, "finished": "2026-12-14T18:24:00-05:00"}, True)
    assert evening["title"] == "Good evening" and evening["body"].startswith("Your briefing is ready")
    bad = notify.briefing_message({"ok": False, "problems": ["data collection failed"]}, True)
    assert bad["title"] == "Briefing didn't finish" and "data collection failed" in bad["body"]


def test_nothing_happens_without_devices(home, monkeypatch):
    monkeypatch.setattr(notify, "_in_background", lambda *a: pytest.fail("should not start"))
    notify.approval_waiting(SimpleNamespace(id="a1"))
    notify.briefing_finished({"ok": True})


def test_lists_key_cannot_turn_notifications_on(home, monkeypatch):
    from shield.lists import access
    from tests.lists.test_lists_server import KEY, _client

    monkeypatch.delenv("SHIELD_LISTS_KEY", raising=False)
    family = {"Authorization": f"Bearer {access.new_lists_key()}"}
    client = _client()
    _, _, sub = _device()
    assert client.post("/api/notifications/devices", json={"subscription": sub}, headers=family).status_code == 401
    owner = {"Authorization": f"Bearer {KEY}"}
    r = client.post("/api/notifications/devices", json={"subscription": sub, "name": "iPhone"}, headers=owner)
    assert r.status_code == 200, r.text
    overview = client.get("/api/notifications", headers=owner).json()
    assert len(webpush.unb64url(overview["public_key"])) == 65
    assert overview["devices"][0]["name"] == "iPhone"
