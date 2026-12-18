"""Shared fixtures — clear all registries and the event bus between tests."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# Set BEFORE importing shield.core.config: DEFAULT_CONFIG_DIR /
# DEFAULT_CONFIG_PATH are resolved once at import time (the install-script
# model, where SHIELD_HOME is set before the process starts). Without
# this, the very first import of shield.core.config in the session --
# this file imports it below, and it's transitively imported by nearly
# everything -- permanently binds those constants (and the ~45 modules that
# reference them) to the developer's real ~/.shield for the rest of the
# run, so tests touching e.g. AgentConfigEvolver or LearningOrchestrator
# read/write real files under the developer's home directory (#787).
_MISSING = object()
_ORIGINAL_SHIELD_HOME = os.environ.get("SHIELD_HOME", _MISSING)
_ORIGINAL_SHIELD_CONFIG = os.environ.get("SHIELD_CONFIG", _MISSING)
_TEST_HOME = Path(tempfile.mkdtemp(prefix="shield-test-home-"))
_TEST_HOME_CLEANED = False
os.environ["SHIELD_HOME"] = str(_TEST_HOME)
# An explicit config path takes precedence inside load_config(). It may point
# at a developer's real file even when SHIELD_HOME is isolated, so remove
# it before config.py and its import-time constants are initialized.
os.environ.pop("SHIELD_CONFIG", None)

from shield.core.config import GpuInfo, HardwareInfo, load_config  # noqa: E402
from shield.core.events import EventBus, reset_event_bus  # noqa: E402
from shield.core.registry import (  # noqa: E402
    AgentRegistry,
    BenchmarkRegistry,
    ChannelRegistry,
    CompressionRegistry,
    ConnectorRegistry,
    EngineRegistry,
    FactStoreRegistry,
    MemoryRegistry,
    MinerRegistry,
    ModelRegistry,
    RouterPolicyRegistry,
    SkillRegistry,
    SpeechRegistry,
    ToolRegistry,
    TTSRegistry,
)


def _cleanup_test_home() -> None:
    """Restore import-time process state exactly once.

    A session fixture is not instantiated for ``--collect-only`` and may not
    be instantiated when collection fails.  Keep the cleanup in a normal
    function so both fixture teardown and pytest's unconditional unconfigure
    hook can call it safely.
    """
    global _TEST_HOME_CLEANED

    if _TEST_HOME_CLEANED:
        return
    _TEST_HOME_CLEANED = True

    load_config.cache_clear()
    shutil.rmtree(_TEST_HOME, ignore_errors=True)

    if _ORIGINAL_SHIELD_HOME is _MISSING:
        os.environ.pop("SHIELD_HOME", None)
    else:
        os.environ["SHIELD_HOME"] = str(_ORIGINAL_SHIELD_HOME)
    if _ORIGINAL_SHIELD_CONFIG is _MISSING:
        os.environ.pop("SHIELD_CONFIG", None)
    else:
        os.environ["SHIELD_CONFIG"] = str(_ORIGINAL_SHIELD_CONFIG)


def pytest_unconfigure(config: pytest.Config) -> None:
    """Clean up even when pytest never starts the session fixture."""
    _cleanup_test_home()


@pytest.fixture(scope="session", autouse=True)
def _cleanup_session_test_home():
    """Keep the import-time home alive through normal fixture teardown."""
    yield
    _cleanup_test_home()


@pytest.fixture(autouse=True)
def _no_update_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never let the CLI's PyPI update-check nag run during tests.

    ``check_for_updates`` writes its banner to stderr, which ``CliRunner``
    merges into ``result.output`` — polluting JSON/CSV output of any test
    that invokes a CLI command. It already self-disables when ``CI`` is
    set, but that only helps in CI; locally (e.g. a dev with a stale
    version-check cache and network access) it fires for real.
    """
    monkeypatch.setenv("SHIELD_NO_UPDATE_CHECK", "1")


@pytest.fixture(autouse=True)
def _isolated_shield_home(monkeypatch: pytest.MonkeyPatch) -> None:
    """Re-assert SHIELD_HOME and clear load_config()'s cache per test.

    Two related leaks (#787): (1) something changing SHIELD_HOME
    without going through monkeypatch, so it never gets reverted for later
    tests -- re-asserting it here every test is a cheap defense regardless
    of cause; (2) load_config()'s functools.lru_cache(maxsize=1) serving a
    config computed under a *different* test's environment/monkeypatched
    values instead of the current test's.
    """
    monkeypatch.setenv("SHIELD_HOME", str(_TEST_HOME))
    monkeypatch.delenv("SHIELD_CONFIG", raising=False)
    load_config.cache_clear()
    yield
    load_config.cache_clear()


@pytest.fixture(autouse=True)
def _reset_local_only_policy(monkeypatch: pytest.MonkeyPatch):
    """Reset the process-wide local-only and tool policies around each test.

    ``load_config()`` latches the policy for the rest of the process, which
    in a test run would leak from one test into every later one.
    """
    from shield.security import local_only, tool_policy

    monkeypatch.delenv("SHIELD_LOCAL_ONLY", raising=False)
    local_only._reset_for_tests()
    tool_policy._reset_for_tests()
    yield
    local_only._reset_for_tests()
    tool_policy._reset_for_tests()


@pytest.fixture(autouse=True)
def _tool_policy_inert_unless_requested(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep ``load_config()`` from switching on the tool allowlist mid-test.

    Many tests exercise tools such as ``file_read`` or ``shell_exec`` on
    purpose, and agent code calls ``load_config()`` internally. The allowlist
    itself is tested in tests/security/test_tool_policy.py, which requests the
    ``real_tool_policy`` fixture to get the production behaviour.
    """
    if "real_tool_policy" in request.fixturenames:
        return
    from shield.security import tool_policy

    monkeypatch.setattr(tool_policy, "configure", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _egress_inert_unless_requested(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
):
    """Keep the CLI and app factory from installing the network gate in the
    test process (it patches the socket module). tests/security/test_egress.py
    requests ``real_egress`` to test it."""
    from shield.security import egress

    if "real_egress" not in request.fixturenames:
        monkeypatch.setattr(egress, "install_from_config", lambda *a, **k: None)
        yield
        return
    egress._reset_for_tests()
    yield
    egress._reset_for_tests()


@pytest.fixture
def real_egress() -> None:
    """Opt in to the real network gate (see above)."""


@pytest.fixture
def real_tool_policy() -> None:
    """Opt in to the production tool allowlist behaviour (see above)."""


@pytest.fixture(autouse=True)
def _allow_testclient_host():
    """Starlette's TestClient sends ``Host: testserver``; accept it in tests
    only. The production allowlist is exercised in test_remote_access.py.

    Set and restored directly (not via ``monkeypatch``) because some fixtures
    call ``monkeypatch.undo()``, which would drop it mid-test.
    """
    try:
        from shield.server import remote_access
    except ImportError:
        yield
        return
    original = remote_access.LOOPBACK_HOSTS
    remote_access.LOOPBACK_HOSTS = original | {"testserver"}
    try:
        yield
    finally:
        remote_access.LOOPBACK_HOSTS = original


@pytest.fixture
def cloud_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Switch the local-only policy off for a test that exercises a cloud
    feature on purpose (even if the test calls ``load_config``)."""
    from shield.security import local_only

    monkeypatch.setattr(local_only, "is_enabled", lambda config=None: False)


@pytest.fixture(autouse=True)
def _clean_registries() -> None:
    """Ensure each test starts with empty registries and a fresh event bus."""
    ModelRegistry.clear()
    EngineRegistry.clear()

    # Restore built-in engines after clearing registries.
    import sys

    engine_modules = (
        ("shield.engine.nim", ("nim", "NIMEngine")),
    )

    for module_name, (key, class_name) in engine_modules:
        module = sys.modules.get(module_name)
        if module is not None:
            EngineRegistry.register_value(key, getattr(module, class_name))



    MemoryRegistry.clear()
    FactStoreRegistry.clear()
    MinerRegistry.clear()
    AgentRegistry.clear()

    ToolRegistry.clear()
    RouterPolicyRegistry.clear()
    BenchmarkRegistry.clear()
    ChannelRegistry.clear()
    SpeechRegistry.clear()
    CompressionRegistry.clear()
    ConnectorRegistry.clear()
    TTSRegistry.clear()
    SkillRegistry.clear()
    reset_event_bus()


# ---------------------------------------------------------------------------
# Hardware fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def nvidia_gpu() -> GpuInfo:
    """NVIDIA A100 GPU fixture."""
    return GpuInfo(vendor="nvidia", name="NVIDIA A100-SXM4-80GB", vram_gb=80.0, count=1)


@pytest.fixture
def nvidia_consumer_gpu() -> GpuInfo:
    """NVIDIA consumer GPU fixture."""
    return GpuInfo(
        vendor="nvidia",
        name="NVIDIA GeForce RTX 4090",
        vram_gb=24.0,
        count=1,
    )


@pytest.fixture
def nvidia_multi_gpu() -> GpuInfo:
    """NVIDIA multi-GPU fixture."""
    return GpuInfo(vendor="nvidia", name="NVIDIA H100", vram_gb=80.0, count=4)


@pytest.fixture
def amd_gpu() -> GpuInfo:
    """AMD MI300X GPU fixture."""
    return GpuInfo(vendor="amd", name="AMD Instinct MI300X", vram_gb=192.0, count=1)


@pytest.fixture
def apple_gpu() -> GpuInfo:
    """Apple Silicon GPU fixture."""
    return GpuInfo(vendor="apple", name="Apple M4 Max", vram_gb=128.0, count=1)


@pytest.fixture
def hardware_nvidia(nvidia_gpu: GpuInfo) -> HardwareInfo:
    """Full NVIDIA hardware profile."""
    return HardwareInfo(
        platform="linux",
        cpu_brand="AMD EPYC 7763",
        cpu_count=64,
        ram_gb=512.0,
        gpu=nvidia_gpu,
    )


@pytest.fixture
def hardware_nvidia_consumer(nvidia_consumer_gpu: GpuInfo) -> HardwareInfo:
    """Consumer NVIDIA hardware profile."""
    return HardwareInfo(
        platform="linux",
        cpu_brand="Intel Core i9-14900K",
        cpu_count=24,
        ram_gb=64.0,
        gpu=nvidia_consumer_gpu,
    )


@pytest.fixture
def hardware_amd(amd_gpu: GpuInfo) -> HardwareInfo:
    """Full AMD hardware profile."""
    return HardwareInfo(
        platform="linux",
        cpu_brand="AMD EPYC 9654",
        cpu_count=96,
        ram_gb=768.0,
        gpu=amd_gpu,
    )


@pytest.fixture
def hardware_apple(apple_gpu: GpuInfo) -> HardwareInfo:
    """Apple Silicon hardware profile."""
    return HardwareInfo(
        platform="darwin",
        cpu_brand="Apple M4 Max",
        cpu_count=16,
        ram_gb=128.0,
        gpu=apple_gpu,
    )


@pytest.fixture
def hardware_cpu_only() -> HardwareInfo:
    """CPU-only hardware profile (no GPU)."""
    return HardwareInfo(
        platform="linux",
        cpu_brand="Intel Xeon E5-2686 v4",
        cpu_count=8,
        ram_gb=32.0,
        gpu=None,
    )


# ---------------------------------------------------------------------------
# Engine availability fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def has_ollama() -> bool:
    """Check if Ollama is running locally."""
    try:
        import httpx

        resp = httpx.get("http://localhost:11434/api/tags", timeout=2.0)
        return resp.status_code == 200
    except Exception:
        return False


@pytest.fixture
def has_vllm() -> bool:
    """Check if vLLM is running locally."""
    try:
        import httpx

        resp = httpx.get("http://localhost:8000/v1/models", timeout=2.0)
        return resp.status_code == 200
    except Exception:
        return False


@pytest.fixture
def has_llamacpp() -> bool:
    """Check if llama.cpp server is running locally."""
    try:
        import httpx

        resp = httpx.get("http://localhost:8080/v1/models", timeout=2.0)
        return resp.status_code == 200
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Cloud API key fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def has_openai_key() -> bool:
    """Check if OPENAI_API_KEY is set."""
    return bool(os.environ.get("OPENAI_API_KEY"))


@pytest.fixture
def has_anthropic_key() -> bool:
    """Check if ANTHROPIC_API_KEY is set."""
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


@pytest.fixture
def has_gemini_key() -> bool:
    """Check if GEMINI_API_KEY or GOOGLE_API_KEY is set."""
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))


# ---------------------------------------------------------------------------
# Mock engine factory
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_engine():
    """Factory for mock InferenceEngine instances."""

    def _factory(
        engine_id: str = "mock",
        model_response: str = "Hello!",
        tool_calls: list | None = None,
        models: list[str] | None = None,
    ) -> MagicMock:
        engine = MagicMock()
        engine.engine_id = engine_id
        engine.health.return_value = True
        engine.list_models.return_value = models or ["test-model"]

        result = {
            "content": model_response,
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            "model": "test-model",
            "finish_reason": "stop",
        }
        if tool_calls:
            result["tool_calls"] = tool_calls
            result["finish_reason"] = "tool_calls"
        engine.generate.return_value = result
        return engine

    return _factory


@pytest.fixture
def event_bus() -> EventBus:
    """Fresh EventBus with history recording enabled."""
    return EventBus(record_history=True)


# ---------------------------------------------------------------------------
# Mining sidecar fixtures (shared across tests/mining/ and tests/engine/)
# ---------------------------------------------------------------------------


@pytest.fixture
def sample_sidecar_payload() -> dict:
    """A valid vllm-pearl sidecar payload with all expected fields."""
    return {
        "provider": "vllm-pearl",
        "vllm_endpoint": "http://127.0.0.1:8000/v1",
        "model": "pearl-ai/Llama-3.3-70B-Instruct-pearl",
        "gateway_url": "http://127.0.0.1:8337",
        "gateway_metrics_url": "http://127.0.0.1:8339",
        "container_id": "abc123def456",
        "wallet_address": "prl1qexampleaddress",
        "started_at": 1714867200,
    }


@pytest.fixture
def sidecar_path(tmp_path: Path) -> Path:
    """Path to a (not-yet-written) mining sidecar JSON file."""
    return tmp_path / "mining.json"


@pytest.fixture
def written_sidecar(sidecar_path: Path, sample_sidecar_payload: dict) -> Path:
    """A written mining sidecar JSON file; returns the path."""
    sidecar_path.write_text(json.dumps(sample_sidecar_payload))
    return sidecar_path
