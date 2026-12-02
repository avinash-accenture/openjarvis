"""Life IOS integration: protected window, middleware, /api/lifeios/infer, approvals."""

from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("fastapi", reason="shield[server] not installed")

from fastapi import FastAPI
from fastapi.testclient import TestClient

from shield import lifeios
from shield.actions.store import ActionError, ActionStore
from shield.lifeios import protected_window as pw

CHI = ZoneInfo("America/Chicago")
WINDOW = {
    "label": "Isha/Kriya practice",
    "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    "start": "05:00",
    "end": "07:00",
    "timezone": "America/Chicago",
}


@pytest.fixture
def cos_config(tmp_path, monkeypatch):
    path = tmp_path / "cos-config.json"
    path.write_text(json.dumps({"protected_windows": [WINDOW]}), encoding="utf-8")
    monkeypatch.setenv(pw.ENV_VAR, str(path))
    return path


def _at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 1, hour, minute, tzinfo=CHI)


# ── protected window ──────────────────────────────────────────────────────


def test_off_when_not_configured(monkeypatch) -> None:
    monkeypatch.delenv(pw.ENV_VAR, raising=False)
    assert not pw.enabled()
    assert not pw.active(_at(6))


@pytest.mark.parametrize(
    "hour,minute,expected",
    [
        (4, 59, False),
        (5, 0, True),
        (6, 30, True),
        (6, 59, True),
        (7, 0, False),
        (12, 0, False),
    ],
)
def test_window_edges(cos_config, hour, minute, expected) -> None:
    assert pw.active(_at(hour, minute)) is expected


def test_window_uses_its_own_timezone(cos_config) -> None:
    # 06:30 Chicago == 07:30 New York: still inside the window.
    assert pw.active(datetime(2026, 12, 1, 7, 30, tzinfo=ZoneInfo("America/New_York")))


def test_day_filter(tmp_path, monkeypatch) -> None:
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"protected_windows": [{**WINDOW, "days": ["sun"]}]}))
    monkeypatch.setenv(pw.ENV_VAR, str(path))
    assert not pw.active(_at(6))  # 2026-12-01 is a Tuesday
    assert pw.active(datetime(2026, 12, 6, 6, 0, tzinfo=CHI))  # Sunday


def test_window_across_midnight(tmp_path, monkeypatch) -> None:
    path = tmp_path / "c.json"
    path.write_text(
        json.dumps(
            {"protected_windows": [{**WINDOW, "start": "23:00", "end": "01:00"}]}
        )
    )
    monkeypatch.setenv(pw.ENV_VAR, str(path))
    assert pw.active(_at(23, 30)) and pw.active(_at(0, 30))
    assert not pw.active(_at(1, 0))


@pytest.mark.parametrize(
    "content", [None, "{not json", json.dumps({"protected_windows": [{"start": "x"}]})]
)
def test_fails_closed_when_config_is_unusable(tmp_path, monkeypatch, content) -> None:
    path = tmp_path / "c.json"
    if content is not None:
        path.write_text(content)
    monkeypatch.setenv(pw.ENV_VAR, str(path))
    state = pw.status(_at(12))
    assert state.active and "failing closed" in state.reason


# ── server wiring ─────────────────────────────────────────────────────────


class FakeEngine:
    def __init__(self, content="task", fail=False):
        self.content, self.fail, self.calls = content, fail, []

    def generate(self, messages, *, model, temperature, max_tokens, **kw):
        if self.fail:
            raise RuntimeError("boom")
        self.calls.append((messages, model, temperature, max_tokens))
        return {"content": self.content, "usage": {"total_tokens": 3}}


def _app(engine=None, model="qwen3.5:4b") -> FastAPI:
    app = FastAPI()
    app.state.engine, app.state.model = engine, model

    @app.get("/v1/models")
    async def models():
        return {"data": []}

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    lifeios.install(app)
    return app


BODY = {"task": "classify", "system": "One word.", "user": "Pay Amex by Dec 2"}


def test_install_is_noop_when_disabled(monkeypatch) -> None:
    monkeypatch.delenv(pw.ENV_VAR, raising=False)
    app = FastAPI()
    assert lifeios.install(app) is False
    assert TestClient(app).post("/api/lifeios/infer", json=BODY).status_code == 404


def test_infer_calls_engine_directly(cos_config, monkeypatch) -> None:
    monkeypatch.setattr(pw, "status", lambda now=None: pw.WindowStatus(False))
    engine = FakeEngine("task")
    resp = TestClient(_app(engine)).post("/api/lifeios/infer", json=BODY)
    assert resp.status_code == 200
    assert resp.json() == {
        "task": "classify",
        "model": "qwen3.5:4b",
        "content": "task",
        "usage": {"total_tokens": 3},
    }
    messages, model, temperature, _ = engine.calls[0]
    assert [m.role.value for m in messages] == ["system", "user"]
    assert model == "qwen3.5:4b" and temperature == 0.0


def test_infer_errors(cos_config, monkeypatch) -> None:
    monkeypatch.setattr(pw, "status", lambda now=None: pw.WindowStatus(False))
    assert (
        TestClient(_app(None)).post("/api/lifeios/infer", json=BODY).status_code == 503
    )
    assert (
        TestClient(_app(FakeEngine(fail=True)))
        .post("/api/lifeios/infer", json=BODY)
        .status_code
        == 502
    )
    client = TestClient(_app(FakeEngine()))
    assert (
        client.post(
            "/api/lifeios/infer", json={**BODY, "task": "send_email"}
        ).status_code
        == 422
    )


def test_middleware_blocks_api_but_not_health(cos_config, monkeypatch) -> None:
    monkeypatch.setattr(
        pw, "status", lambda now=None: pw.WindowStatus(True, "test window")
    )
    engine = FakeEngine()
    client = TestClient(_app(engine))
    for path in ("/v1/models",):
        assert client.get(path).status_code == 503
    resp = client.post("/api/lifeios/infer", json=BODY)
    assert resp.status_code == 503 and "test window" in resp.json()["detail"]
    assert engine.calls == []
    assert client.get("/health").status_code == 200


# ── approvals ─────────────────────────────────────────────────────────────


def test_approval_refused_inside_window(tmp_path, cos_config, monkeypatch) -> None:
    store = ActionStore(tmp_path / "actions.db", audit_file=tmp_path / "audit.jsonl")
    try:
        action = store.propose(
            "email_send",
            {"to": ["a@example.com"], "cc": [], "subject": "s", "body": "b"},
            "Send email",
        )
        monkeypatch.setattr(
            pw, "status", lambda now=None: pw.WindowStatus(True, "test window")
        )
        ran = []
        with pytest.raises(ActionError, match="protected window"):
            store.approve(
                action.id, action.payload_hash, lambda a: ran.append(a) or "Sent."
            )
        assert ran == [] and store.get(action.id).status == "pending"
        monkeypatch.setattr(pw, "status", lambda now=None: pw.WindowStatus(False))
        assert (
            store.approve(action.id, action.payload_hash, lambda a: "Sent.").status
            == "done"
        )
    finally:
        store.close()
