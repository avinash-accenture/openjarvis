"""Smoke test that the tmp_shield_home fixture works."""

from __future__ import annotations

from pathlib import Path

from shield.core import config as config_mod


def test_fixture_redirects_default_config_dir(tmp_shield_home: Path) -> None:
    assert config_mod.DEFAULT_CONFIG_DIR == tmp_shield_home
    assert tmp_shield_home.exists()
    assert (tmp_shield_home / ".state").exists()
    assert (tmp_shield_home / ".state" / "models").exists()


def test_fixture_redirects_config_path(tmp_shield_home: Path) -> None:
    assert config_mod.DEFAULT_CONFIG_PATH == tmp_shield_home / "config.toml"
