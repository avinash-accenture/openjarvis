# ruff: noqa: E501
"""Your requests first; background model work waits for you, heat and battery."""

from __future__ import annotations

import os
import time

import pytest

from shield.core import workload as wl

THERM_HOT = """Note: No thermal warning level has been recorded
2026-12-18 07:02:11 -0500 CPU Power notify
\tCPU_Scheduler_Limit \t= 100
\tCPU_Available_CPUs \t= 8
\tCPU_Speed_Limit \t= 70
"""
THERM_COOL = THERM_HOT.replace("= 70", "= 100")
BATT_AC = "Now drawing from 'AC Power'\n -InternalBattery-0 (id=1)\t100%; charged;"
BATT_BATTERY = "Now drawing from 'Battery Power'\n -InternalBattery-0\t80%; discharging;"


@pytest.fixture(autouse=True)
def _clean(tmp_path, monkeypatch):
    monkeypatch.setattr(wl, "run_dir", lambda: tmp_path / "run")
    monkeypatch.setattr(wl, "log_path", lambda: tmp_path / "workload.jsonl")
    wl._reset_for_tests()
    yield
    wl._reset_for_tests()


def _set_heat(monkeypatch, therm=THERM_COOL, batt=BATT_AC):
    reader = {"therm": therm, "batt": batt}
    wl._reset_for_tests()
    monkeypatch.setattr(wl, "read_heat", lambda **_: wl.Heat(wl.parse_therm(reader["therm"]), wl.parse_batt(reader["batt"])))
    return reader


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


def test_parse_pmset():
    assert wl.parse_therm(THERM_HOT) == 70
    assert wl.parse_therm(THERM_COOL) == 100
    assert wl.parse_therm("") is None
    assert wl.parse_batt(BATT_AC) is False
    assert wl.parse_batt(BATT_BATTERY) is True
    assert wl.parse_batt("") is None


def test_heat_reading_is_cached():
    calls = []

    def reader(kind):
        calls.append(kind)
        return THERM_HOT if kind == "therm" else BATT_BATTERY

    heat = wl.read_heat(reader=reader)
    assert heat.hot and heat.cpu_limit == 70 and heat.on_battery
    assert "70%" in heat.describe() and "battery" in heat.describe()
    wl.read_heat(reader=reader)
    assert calls == ["therm", "batt"]  # second call served from the cache
    assert wl.cached_heat() is heat
    wl.read_heat(reader=reader, max_age=0)
    assert len(calls) == 4


def test_interactive_calls_never_wait(monkeypatch):
    _set_heat(monkeypatch, THERM_HOT, BATT_BATTERY)
    assert wl.wait_turn() == 0.0
    with wl.model_call():
        assert wl.interactive_busy() == 1


def test_interactive_marker_lingers_for_grace_then_clears():
    with wl.interactive_call():
        assert wl.interactive_busy() == 1
    assert wl.interactive_busy() == 1  # just finished: still counts
    later = time.time() + wl.GRACE_SECONDS + 1
    assert wl.interactive_busy(now=later) == 0
    assert list((wl.run_dir()).iterdir()) == []  # cleaned up


def test_dead_active_marker_expires():
    folder = wl.run_dir()
    folder.mkdir(parents=True)
    marker = folder / "999-1-0"
    marker.write_text("active")
    old = time.time() - wl.STALE_SECONDS - 5
    os.utime(marker, (old, old))
    assert wl.interactive_busy() == 0


def test_background_runs_at_once_when_cool_and_idle(monkeypatch):
    _set_heat(monkeypatch)
    clock = Clock()
    with wl.background("test job"):
        assert wl.wait_turn(sleep=clock.sleep, clock=clock) == 0
    assert wl.read_log() == []


def test_background_waits_for_your_request(monkeypatch):
    _set_heat(monkeypatch)
    clock = Clock()
    busy = iter([1, 1, 1, 0])
    monkeypatch.setattr(wl, "interactive_busy", lambda now=None: next(busy))
    with wl.background("morning briefing"):
        waited = wl.wait_turn(sleep=clock.sleep, clock=clock)
    assert waited == 3 * wl.POLL_SECONDS
    entry = wl.read_log()[-1]
    assert entry["job"] == "morning briefing" and entry["because"] == ["you're using Sam"]


def test_heat_wait_is_capped_per_job(monkeypatch):
    _set_heat(monkeypatch, THERM_HOT)
    clock = Clock()
    cfg = wl.Settings(max_wait_minutes=1)
    with wl.background("morning briefing"):
        first = wl.wait_turn(cfg=cfg, sleep=clock.sleep, clock=clock)
        second = wl.wait_turn(cfg=cfg, sleep=clock.sleep, clock=clock)
    assert first == pytest.approx(60)  # used the whole allowance
    assert second == 0  # allowance spent: the job runs, late but not missing
    assert "hot" in wl.read_log()[0]["because"][0]


def test_battery_and_heat_respect_settings(monkeypatch):
    _set_heat(monkeypatch, THERM_HOT, BATT_BATTERY)
    assert len(wl.reasons_to_wait(cfg=wl.Settings())) == 2
    off = wl.Settings(pause_when_hot=False, pause_on_battery=False)
    assert wl.reasons_to_wait(cfg=off) == []


def test_background_context_is_scoped():
    assert wl.current_job() is None
    with wl.background("a"):
        assert wl.current_job() == "a"
    assert wl.current_job() is None


@pytest.mark.asyncio
async def test_async_background_waits_without_blocking(monkeypatch):
    _set_heat(monkeypatch)
    seen = []
    monkeypatch.setattr(wl, "wait_turn", lambda cfg=None: seen.append("waited") or 0.0)
    async with wl.model_call_async():
        assert wl.interactive_busy() == 1
    with wl.background("job"):
        async with wl.model_call_async():
            pass
    assert seen == ["waited"]


def test_ollama_generate_goes_through_the_queue(monkeypatch):
    import httpx

    from shield.core.types import Message, Role
    from shield.engine.ollama import OllamaEngine

    order = []
    monkeypatch.setattr(wl, "wait_turn", lambda **_: order.append("wait") or 0.0)

    def handler(request):
        order.append("ollama")
        return httpx.Response(200, json={"message": {"content": "hi"}, "done": True})

    engine = OllamaEngine(host="http://127.0.0.1:11434")
    engine._client = httpx.Client(base_url="http://127.0.0.1:11434", transport=httpx.MockTransport(handler))
    messages = [Message(role=Role.USER, content="hello")]
    engine.generate(messages, model="m")
    assert order == ["ollama"] and wl.interactive_busy() == 1
    with wl.background("briefing"):
        engine.generate(messages, model="m")
    assert order == ["ollama", "wait", "ollama"]
