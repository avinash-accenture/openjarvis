"""Ollama request defaults from [engine.ollama]: context, keep-alive, threads."""

from __future__ import annotations

import pytest

from openjarvis.engine import ollama


@pytest.fixture(autouse=True)
def _restore_defaults(monkeypatch):
    monkeypatch.setattr(ollama, "_DEFAULTS", dict(ollama._DEFAULTS))
    monkeypatch.delenv("JARVIS_NUM_CTX", raising=False)


def _options(**kwargs):
    return ollama._ollama_request_options(temperature=0, max_tokens=10, kwargs=kwargs)


def test_config_sets_context_threads_and_keep_alive() -> None:
    ollama.configure_defaults(num_ctx=16384, keep_alive="2h", num_thread=6)
    assert _options()["num_ctx"] == 16384
    assert _options()["num_thread"] == 6
    assert ollama._with_keep_alive({})["keep_alive"] == "2h"
    ollama.configure_defaults(keep_alive="-1")
    assert ollama._with_keep_alive({})["keep_alive"] == -1


def test_explicit_and_env_values_win(monkeypatch) -> None:
    ollama.configure_defaults(num_ctx=8192)
    assert _options(num_ctx=4096)["num_ctx"] == 4096
    monkeypatch.setenv("JARVIS_NUM_CTX", "12288")
    assert _options()["num_ctx"] == 12288


def test_zero_threads_and_empty_keep_alive_are_left_out() -> None:
    ollama.configure_defaults(num_thread=0, keep_alive="")
    assert "num_thread" not in _options()
    assert "keep_alive" not in ollama._with_keep_alive({})


def test_load_config_installs_the_defaults(tmp_path) -> None:
    from openjarvis.core.config import load_config

    cfg = tmp_path / "config.toml"
    cfg.write_text('[engine.ollama]\nnum_ctx = 12000\nkeep_alive = "45m"\n')
    load_config(cfg)
    assert _options()["num_ctx"] == 12000
    assert ollama._with_keep_alive({})["keep_alive"] == "45m"


def test_generate_sends_keep_alive() -> None:
    import httpx

    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        seen.update(json.loads(request.content))
        return httpx.Response(
            200, json={"message": {"role": "assistant", "content": "ok"}, "done": True}
        )

    engine = ollama.OllamaEngine(host="http://localhost:11434")
    engine._client = httpx.Client(
        base_url="http://localhost:11434", transport=httpx.MockTransport(handler)
    )
    from openjarvis.core.types import Message, Role

    engine.generate([Message(role=Role.USER, content="hi")], model="m")
    assert seen["keep_alive"] == "30m" and seen["options"]["num_ctx"] == 16384
