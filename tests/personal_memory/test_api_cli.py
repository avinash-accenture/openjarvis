"""Memory API (behind the key) and CLI."""

from __future__ import annotations

import pytest


@pytest.fixture
def api(memory_store):
    pytest.importorskip("fastapi")
    from unittest.mock import MagicMock

    from fastapi.testclient import TestClient

    from shield.core.config import ShieldConfig
    from shield.server.app import create_app

    engine = MagicMock()
    engine.list_models.return_value = ["m"]
    cfg = ShieldConfig()
    cfg.analytics.enabled = False
    cfg.traces.enabled = False
    cfg.security.enabled = False
    key = "shield_sk_" + "k" * 40
    client = TestClient(create_app(engine, "m", config=cfg, api_key=key))
    return client, {"Authorization": f"Bearer {key}"}


def test_api_round_trip(api, memory_store) -> None:
    client, auth = api
    assert client.get("/api/memories").status_code == 401
    added = client.post(
        "/api/memories", json={"text": "I'm vegetarian"}, headers=auth
    ).json()
    assert added["status"] == "active" and added["source"] == "you"
    refused = client.post(
        "/api/memories", json={"text": "my PIN is 1234"}, headers=auth
    )
    assert refused.status_code == 422
    edited = client.patch(
        f"/api/memories/{added['id']}",
        json={"text": "I'm vegan", "pinned": True},
        headers=auth,
    ).json()
    assert edited["text"] == "I'm vegan" and edited["pinned"] and edited["versions"]
    suggestion = memory_store.add("Likes jazz", source="assistant", trusted=False)
    assert (
        client.post(f"/api/memories/{suggestion.id}/accept", headers=auth).json()[
            "status"
        ]
        == "active"
    )
    assert (
        client.get("/api/memories?q=vegan", headers=auth).json()["memories"][0]["id"]
        == added["id"]
    )
    assert (
        client.delete(f"/api/memories/{added['id']}", headers=auth).status_code == 200
    )
    assert memory_store.get(added["id"]) is None


def test_cli(memory_store) -> None:
    from click.testing import CliRunner

    from shield.cli.memories_cmd import memories

    runner = CliRunner()
    assert (
        runner.invoke(memories, ["add", "My", "manager", "is", "Dana"]).exit_code == 0
    )
    assert "Dana" in runner.invoke(memories, ["search", "manager"]).output
    assert (
        runner.invoke(memories, ["edit", "k1", "My manager is Dana Lee"]).exit_code == 0
    )
    assert "Dana Lee" in runner.invoke(memories, ["export"]).output
    assert runner.invoke(memories, ["add", "my", "password", "is", "x"]).exit_code != 0
    assert runner.invoke(memories, ["forget", "k1"]).exit_code == 0
    assert memory_store.list() == []
