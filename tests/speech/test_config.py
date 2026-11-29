"""Tests for speech configuration."""

from shield.core.config import ShieldConfig, SpeechConfig


def test_speech_config_defaults():
    cfg = SpeechConfig()
    assert cfg.backend == "auto"
    assert cfg.model == "base"
    assert cfg.language == ""
    assert cfg.device == "auto"
    assert cfg.compute_type == "float16"


def test_shield_config_has_speech():
    cfg = ShieldConfig()
    assert hasattr(cfg, "speech")
    assert isinstance(cfg.speech, SpeechConfig)
    assert cfg.speech.backend == "auto"


def test_shield_system_has_speech_backend():
    """ShieldSystem has a speech_backend attribute."""
    from shield.system import ShieldSystem

    assert "speech_backend" in ShieldSystem.__dataclass_fields__
