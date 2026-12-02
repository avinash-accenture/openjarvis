# ruff: noqa: E501
"""Voice: macOS say output formats, whisper.cpp speech-to-text, /api/ask."""

from __future__ import annotations

import stat
import sys
from pathlib import Path

import pytest

from shield.speech import macos_say, whisper_cpp
from shield.speech.whisper_cpp import WhisperCppBackend, sniff_format


def _script(path: Path, body: str) -> str:
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


# ---------------------------------------------------------------------------
# macOS say: AIFF, WAV and M4A
# ---------------------------------------------------------------------------


@pytest.fixture
def fake_macos(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "calls.log"
    # say -v VOICE -r RATE -o OUT TEXT  -> write an AIFF-looking file
    _script(
        bindir / "say",
        'if [ "$1" = "-v" ] && [ "$2" = "?" ]; then\n'
        '  printf "Daniel              en_GB    # Hello\\n'
        "Samantha            en_US    # Hello\\n"
        "Serena (Premium)    en_GB    # Hello\\n"
        'Serena              en_GB    # Hello\\n"; exit 0; fi\n'
        f'echo "say $@" >> {log}\n'
        'while [ $# -gt 0 ]; do case "$1" in -o) out="$2"; shift;; esac; shift; done\n'
        'printf "FORM....AIFF" > "$out"\n',
    )
    # afconvert ARGS SRC DST -> copy with a marker
    _script(
        bindir / "afconvert",
        f'echo "afconvert $@" >> {log}\n'
        "for last; do :; done\n"
        'printf "CONVERTED" > "$last"\n',
    )
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.setattr(macos_say.sys, "platform", "darwin")
    return log


def test_aiff_is_default(fake_macos) -> None:
    result = macos_say.MacOSSayBackend().synthesize("Hello", voice_id="Samantha")
    assert result.audio.startswith(b"FORM")
    assert "afconvert" not in fake_macos.read_text()


def test_m4a_is_converted(fake_macos) -> None:
    result = macos_say.MacOSSayBackend().synthesize(
        "Hello", voice_id="Serena", speed=0.72, output_format="m4a"
    )
    assert result.audio == b"CONVERTED"
    log = fake_macos.read_text()
    assert "-v Serena (Premium) -r 126" in log  # best edition; 175 wpm x 0.72
    assert "-f m4af -d aac" in log


def test_wav_is_written_by_say_directly(fake_macos) -> None:
    result = macos_say.MacOSSayBackend().synthesize("Hello", voice_id="Serena", output_format="wav")
    assert result.format == "wav"
    log = fake_macos.read_text()
    assert "--file-format=WAVE --data-format=LEI16@22050" in log
    assert "afconvert" not in log  # one process per sentence, not two


def test_voice_list_is_read_once(fake_macos, tmp_path) -> None:
    counter = tmp_path / "bin" / "say"
    counter.write_text(counter.read_text().replace('if [ "$1" = "-v" ] && [ "$2" = "?" ]; then\n', 'if [ "$1" = "-v" ] && [ "$2" = "?" ]; then\n  echo listed >> ' + str(fake_macos) + '\n', 1))
    backend = macos_say.MacOSSayBackend()
    backend.synthesize("One", voice_id="Serena")
    backend.synthesize("Two", voice_id="Serena")
    assert fake_macos.read_text().count("listed") == 1


def test_unknown_format_is_refused(fake_macos) -> None:
    with pytest.raises(ValueError, match="m4a"):
        macos_say.MacOSSayBackend().synthesize("Hello", output_format="flac")


def test_british_female_is_the_default_server_voice() -> None:
    from shield.core.config import ShieldConfig
    from shield.speech._tts_discovery import TTS_BACKEND_ORDER, default_voice_for

    speech = ShieldConfig().speech
    assert (speech.tts_backend, speech.voice_id, speech.voice_speed) == (
        "macos_say",
        "Serena",
        0.72,
    )
    assert TTS_BACKEND_ORDER[0] == "macos_say"
    assert default_voice_for("macos_say") == "Serena"


def _voices(*names_and_locales):
    return dict(names_and_locales)


@pytest.mark.parametrize(
    ("requested", "installed", "expected"),
    [
        # The best installed edition of the requested voice.
        (
            "Serena",
            [("Serena", "en_GB"), ("Serena (Premium)", "en_GB")],
            "Serena (Premium)",
        ),
        (
            "Serena",
            [("Serena (Enhanced)", "en_GB"), ("Serena", "en_GB")],
            "Serena (Enhanced)",
        ),
        # An exact installed name is kept.
        ("Serena", [("Serena", "en_GB")], "Serena"),
        ("Kate (Enhanced)", [("Kate (Enhanced)", "en_GB")], "Kate (Enhanced)"),
        # Not installed: another British female voice, never Daniel (male).
        (
            "Serena",
            [("Daniel", "en_GB"), ("Kate", "en_GB"), ("Samantha", "en_US")],
            "Kate",
        ),
        (
            "Serena",
            [("Daniel", "en_GB"), ("Martha (Premium)", "en_GB")],
            "Martha (Premium)",
        ),
        # No British female voice: Samantha, then nothing (system voice).
        ("Serena", [("Daniel", "en_GB"), ("Samantha", "en_US")], "Samantha"),
        ("Serena", [("Daniel", "en_GB"), ("Alex", "en_US")], None),
        # An unknown British voice that is not on the male list.
        ("Serena", [("Daniel", "en_GB"), ("Fiona", "en_GB")], "Fiona"),
    ],
)
def test_voice_resolution(requested, installed, expected) -> None:
    assert macos_say.resolve_voice(requested, _voices(*installed)) == expected


def test_say_listing_is_parsed() -> None:
    listing = (
        "Daniel              en_GB    # Hello! My name is Daniel.\n"
        "Serena (Premium)    en_GB    # Hello! My name is Serena.\n"
        "Eddy (English (UK)) en_GB    # Hello! My name is Eddy.\n"
        "Samantha            en_US    # Hello! My name is Samantha.\n"
    )
    import subprocess
    from unittest.mock import patch

    done = subprocess.CompletedProcess([], 0, stdout=listing, stderr="")
    with patch.object(macos_say.subprocess, "run", return_value=done):
        voices = macos_say.installed_voices("/usr/bin/say")
    assert voices["Serena (Premium)"] == "en_GB"
    assert voices["Samantha"] == "en_US"
    assert voices["Eddy (English (UK))"] == "en_GB"


def test_missing_voice_falls_back_without_failing(fake_macos) -> None:
    result = macos_say.MacOSSayBackend().synthesize("Hello", voice_id="Stephanie")
    assert result.voice_id == "Serena (Premium)"


# ---------------------------------------------------------------------------
# whisper.cpp speech-to-text
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "fmt"),
    [
        (b"RIFF\x00\x00\x00\x00WAVEfmt ", "wav"),
        (b"\x1a\x45\xdf\xa3rest", "webm"),
        (b"\x00\x00\x00\x1cftypM4A ", "m4a"),
        (b"OggS\x00", "ogg"),
        (b"FORM\x00\x00\x00\x00AIFF", "aiff"),
        (b"ID3\x04", "mp3"),
    ],
)
def test_sniff_format_ignores_misleading_names(data, fmt) -> None:
    assert sniff_format(data, "webm") == fmt


@pytest.fixture
def fake_whisper(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "calls.log"
    _script(
        bindir / "afconvert",
        f'echo "afconvert $@" >> {log}\nfor last; do :; done\n'
        'printf "RIFF0000WAVEdata" > "$last"\n',
    )
    _script(
        bindir / "whisper-cli",
        f'echo "whisper $@" >> {log}\n'
        'while [ $# -gt 0 ]; do case "$1" in -of) of="$2"; shift;; esac; shift; done\n'
        'printf "  What is on my\\n calendar tomorrow?  " > "$of.txt"\n',
    )
    monkeypatch.setenv("PATH", str(bindir))
    model = tmp_path / "ggml-base.en.bin"
    model.write_bytes(b"model")
    return log, model


@pytest.mark.skipif(sys.platform == "win32", reason="shell script fakes")
def test_transcribes_iphone_recording_with_afconvert(fake_whisper) -> None:
    log, model = fake_whisper
    backend = WhisperCppBackend(model_path=str(model))
    assert backend.health()
    result = backend.transcribe(b"\x00\x00\x00\x1cftypM4A data", format="webm")
    assert result.text == "What is on my calendar tomorrow?"
    calls = log.read_text()
    assert "LEI16@16000 -c 1" in calls and "input.m4a" in calls
    assert "-l en" in calls and "-nt" in calls


@pytest.mark.skipif(sys.platform == "win32", reason="shell script fakes")
def test_webm_without_ffmpeg_gives_a_clear_error(fake_whisper) -> None:
    _, model = fake_whisper
    with pytest.raises(RuntimeError, match="ffmpeg"):
        WhisperCppBackend(model_path=str(model)).transcribe(b"\x1a\x45\xdf\xa3x")


def test_missing_binary_or_model_is_unhealthy(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    assert not WhisperCppBackend(model_path=str(tmp_path / "none.bin")).health()
    with pytest.raises(RuntimeError, match="not installed"):
        WhisperCppBackend().transcribe(b"RIFF")


def test_discovery_offers_whisper_cpp(fake_whisper, monkeypatch) -> None:
    from shield.core.config import ShieldConfig
    from shield.speech import _discovery

    _, model = fake_whisper
    cfg = ShieldConfig()
    cfg.speech.whisper_cpp_model = str(model)
    from shield.core.registry import SpeechRegistry

    if not SpeechRegistry.contains("whisper_cpp"):
        SpeechRegistry.register_value("whisper_cpp", WhisperCppBackend)
    monkeypatch.setattr(_discovery, "DISCOVERY_ORDER", ["whisper_cpp"])
    backend = _discovery.get_speech_backend(cfg)
    assert isinstance(backend, WhisperCppBackend)
    assert whisper_cpp.default_model_path().name == "ggml-base.en.bin"


# ---------------------------------------------------------------------------
# /api/ask for Shortcuts, and briefing audio type
# ---------------------------------------------------------------------------


def test_spoken_text_strips_citations_markdown_and_links() -> None:
    from shield.server.assistant_routes import spoken_text

    answer = (
        "**Tomorrow** you have:\n- Dentist at 2:00 PM [e1a2b3c4]\n"
        "- Email from Priya [m12345] see https://x.test/y"
    )
    assert spoken_text(answer) == (
        "Tomorrow you have:. Dentist at 2:00 PM. Email from Priya see"
    )
    assert "http" not in spoken_text(answer)
    assert "[m12345]" not in spoken_text(answer)


def _app(agent=None, key="shield_sk_" + "k" * 40):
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
    app = create_app(engine, "m", agent=agent, config=cfg, api_key=key)
    return TestClient(app), {"Authorization": f"Bearer {key}"}


def test_ask_endpoint_runs_the_agent_and_needs_the_key() -> None:
    from unittest.mock import MagicMock

    agent = MagicMock()
    agent.run.return_value = MagicMock(content="Dentist at 2 PM [e1a2b3c4d].")
    client, auth = _app(agent)
    assert client.post("/api/ask", json={"question": "Tomorrow?"}).status_code == 401
    resp = client.post("/api/ask", json={"question": "Tomorrow?"}, headers=auth)
    assert resp.status_code == 200
    assert resp.json() == {
        "answer": "Dentist at 2 PM [e1a2b3c4d].",
        "spoken": "Dentist at 2 PM.",
    }
    agent.run.assert_called_once_with("Tomorrow?")


def test_ask_rejects_empty_questions() -> None:
    from unittest.mock import MagicMock

    client, auth = _app(MagicMock())
    assert (
        client.post("/api/ask", json={"question": ""}, headers=auth).status_code == 422
    )


def test_bad_configured_whisper_path_falls_back(tmp_path, monkeypatch) -> None:
    from shield.speech import whisper_cpp

    real = tmp_path / "whisper-cli"
    real.write_text("#!/bin/sh\n")
    real.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert whisper_cpp.find_binary("whisper-cli not found") == str(real)
    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.setattr(whisper_cpp, "_SEARCH_DIRS", (str(tmp_path),))
    assert whisper_cpp.find_binary("") == str(real)
