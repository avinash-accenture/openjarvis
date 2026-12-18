# ruff: noqa: E501
"""Lists over HTTP: live stream, Shortcut endpoint, lists key, family logins."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import MagicMock

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from shield.core.config import ShieldConfig  # noqa: E402
from shield.lists import access  # noqa: E402
from shield.server import lists_routes  # noqa: E402
from shield.server.app import create_app  # noqa: E402

KEY = "shield_sk_" + "k" * 40
AUTH = {"Authorization": f"Bearer {KEY}"}
TS_HOST = "macbook.tail1234.ts.net"


def _client(**server) -> TestClient:
    engine = MagicMock()
    engine.engine_id = "ollama"
    engine.list_models.return_value = ["qwen3.5:2b"]
    engine.health.return_value = True
    cfg = ShieldConfig()
    cfg.analytics.enabled = False
    cfg.traces.enabled = False
    cfg.security.enabled = False
    for key, value in server.items():
        setattr(cfg.server, key, value)
    app = create_app(engine, "qwen3.5:2b", engine_name="ollama", config=cfg, api_key=KEY)
    return TestClient(app, base_url=f"https://{TS_HOST}")


def _from(login: str) -> dict:
    return {"Tailscale-User-Login": login, "X-Forwarded-For": "100.64.0.9"}


def test_add_tick_and_snapshot(store):
    client = _client()
    r = client.post("/api/lists/items", json={"list": "costco", "text": "milk, eggs"}, headers={**AUTH, **_from("priya@example.com")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["list"] == "Costco" and [i["text"] for i in body["added"]] == ["milk", "eggs"]
    assert body["added"][0]["added_by"] == "priya"
    item_id = body["added"][0]["id"]
    r = client.patch(f"/api/lists/items/{item_id}", json={"done": True}, headers=AUTH)
    assert r.json()["done"] is True
    snap = client.get("/api/lists", headers=AUTH).json()
    assert {entry["name"] for entry in snap["lists"]} >= {"Costco", "Trader Joe's", "Patel Brothers", "Groceries"}
    assert snap["seq"] == store.head()
    changes = client.get("/api/lists/changes", params={"since": 0}, headers=AUTH).json()
    assert changes["changes"][-1]["data"]["done"] is True


def test_quick_endpoint_for_the_phone_shortcut(store):
    client = _client()
    r = client.post("/api/quick", json={"text": "Hey Sam, add ghee and toor dal to Patel Bros"}, headers=AUTH)
    assert r.json()["text"] == "Added ghee and toor dal to Patel Brothers."
    r = client.post("/api/quick", json={"text": "what do I need from Patel Brothers?"}, headers=AUTH)
    assert r.json()["text"] == "From Patel Brothers you need 2 things: ghee and toor dal."


def test_lists_key_opens_lists_only(store, tmp_path, monkeypatch):
    monkeypatch.delenv("SHIELD_LISTS_KEY", raising=False)
    key = access.new_lists_key()
    assert access.key_file().stat().st_mode & 0o777 == 0o600
    family = {"Authorization": f"Bearer {key}"}
    client = _client()
    assert client.get("/api/lists", headers=family).status_code == 200
    r = client.post("/api/quick", json={"text": "add milk to costco"}, headers=family)
    assert r.json()["handled"] is True
    # Nothing else opens with the lists key.
    for path in ("/api/notes", "/api/memories", "/api/actions", "/v1/models"):
        assert client.get(path, headers=family).status_code == 401, path
    # Non-list questions get no instant answers from the rest of SHIELD.
    r = client.post("/api/quick", json={"text": "note: secret plan"}, headers=family)
    assert r.json()["handled"] is False
    # A new key replaces the old one.
    access.new_lists_key()
    assert client.get("/api/lists", headers=family).status_code == 401


def test_list_only_login_is_kept_to_lists(store):
    client = _client(
        tailscale_allowed_logins=["me@example.com"],
        tailscale_list_only_logins=["priya@example.com"],
    )
    family = {**AUTH, **_from("priya@example.com")}
    assert client.get("/api/lists", headers=family).status_code == 200
    assert client.get("/api/lists", headers=family).json()["lists_only"] is True
    for path in ("/api/notes", "/v1/models", "/openapi.json"):
        assert client.get(path, headers=family).status_code == 403, path
    # The owner is unaffected; strangers are still refused.
    assert client.get("/api/notes", headers={**AUTH, **_from("me@example.com")}).status_code == 200
    assert client.get("/api/lists", headers={**AUTH, **_from("x@example.com")}).status_code == 403


def test_stream_sends_snapshot_then_live_changes(store, monkeypatch):
    monkeypatch.setattr(lists_routes, "POLL_SECONDS", 0.01)

    class FakeRequest:
        calls = 0

        async def is_disconnected(self):
            FakeRequest.calls += 1
            if FakeRequest.calls == 2:  # someone adds an item on another phone
                store.add("Costco", ["milk"], "priya")
            return FakeRequest.calls > 6

    async def collect():
        response = await lists_routes.stream(FakeRequest(), since=-1)
        return [chunk async for chunk in response.body_iterator]

    chunks = asyncio.run(collect())
    events = [c for c in chunks if c.startswith("event:")]
    assert events[0].startswith("event: snapshot")
    change = json.loads(events[1].split("data: ", 1)[1])
    assert change["data"]["text"] == "milk" and change["data"]["added_by"] == "priya"


def test_unknown_api_path_is_json_not_the_app_page(store):
    r = _client().get("/api/no-such-thing", headers=AUTH)
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")
    assert "Update SHIELD" in r.json()["detail"]


class _Agent:
    def __init__(self, answer: str, delay: float = 0.0):
        self.answer, self.delay, self.asked = answer, delay, []

    def run(self, text):
        import time
        from types import SimpleNamespace

        self.asked.append(text)
        time.sleep(self.delay)
        return SimpleNamespace(content=self.answer)


def test_quick_stop_ends_the_siri_loop(store):
    client = _client()
    for said in ("stop", "Sam, that's all", "thanks, bye", "no thanks"):
        r = client.post("/api/quick", json={"text": said}, headers=AUTH).json()
        assert r["end"] is True and r["kind"] == "stop", said
    r = client.post("/api/quick", json={"text": "add milk to costco"}, headers=AUTH).json()
    assert "end" not in r


def test_quick_hands_the_rest_to_the_assistant(store):
    client = _client()
    agent = _Agent("**Priya** said the party is at 7 [e1a2b3c4d5].")
    client.app.state.agent = agent
    r = client.post("/api/quick", json={"text": "what did Priya say about the party?"}, headers=AUTH).json()
    assert r == {"text": "Priya said the party is at 7.", "kind": "answer", "handled": True,
                 "heard": "What did Priya say about the party?"}
    # Instant-only shortcuts and list-only logins never reach the model.
    r = client.post("/api/quick", json={"text": "write a haiku", "full": False}, headers=AUTH).json()
    assert r["handled"] is False and agent.asked == ["What did Priya say about the party?"]


def test_quick_slow_answer_goes_to_the_phone(store, monkeypatch):
    import time

    from shield.push import devices, notify
    from shield.server import lists_routes

    sent = []
    monkeypatch.setattr(lists_routes, "QUICK_WAIT_SECONDS", 0.05)
    monkeypatch.setattr(devices, "devices", lambda: [{"id": "phone"}])
    monkeypatch.setattr(notify, "answer_ready", lambda q, a: sent.append((q, a)))
    client = _client()
    client.app.state.agent = _Agent("It will be sunny.", delay=0.3)
    r = client.post("/api/quick", json={"text": "write a poem about tea"}, headers=AUTH).json()
    assert r["text"] == "That needs a little longer. I'll send the answer to your phone."
    for _ in range(40):
        if sent:
            break
        time.sleep(0.05)
    assert sent == [("Write a poem about tea", "It will be sunny.")]


def test_answer_notification_respects_details():
    from shield.push.notify import answer_message

    assert answer_message("q", "secret", details=False)["body"].startswith("Your answer is ready")
    assert answer_message("q2", "Sunny", details=True)["body"] == "Sunny"
