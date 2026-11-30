"""Readable config.toml errors and `shield config check --fix`."""

from __future__ import annotations

import pytest
from click.testing import CliRunner

from shield.cli.config_cmd import config
from shield.core.config import ConfigFileError, read_config_toml

CURLY = "[engine.ollama]\nkeep_alive = “30m”  # pasted via TextEdit\n"


def test_curly_quotes_are_explained(tmp_path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(CURLY, encoding="utf-8")
    with pytest.raises(ConfigFileError) as info:
        read_config_toml(path)
    message = str(info.value)
    assert "line 2" in message and "curly quotes" in message
    assert "shield config check --fix" in message
    caret_line = message.splitlines()[2]
    assert caret_line.index("^") == message.splitlines()[1].index("“")


def test_duplicate_section_is_explained(tmp_path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[server]\nagent = "personal"\n[server]\nport = 8000\n')
    with pytest.raises(ConfigFileError, match="appears twice"):
        read_config_toml(path)


def test_check_fix_repairs_and_keeps_a_backup(tmp_path, monkeypatch) -> None:
    path = tmp_path / "config.toml"
    path.write_text('[server.auth]\napi_key = "k"\n' + CURLY, encoding="utf-8")
    monkeypatch.setenv("SHIELD_CONFIG", str(path))
    assert CliRunner().invoke(config, ["check"]).exit_code == 1
    result = CliRunner().invoke(config, ["check", "--fix"])
    assert result.exit_code == 0, result.output
    assert read_config_toml(path)["engine"]["ollama"]["keep_alive"] == "30m"
    assert read_config_toml(path)["server"]["auth"]["api_key"] == "k"
    assert "“" in (tmp_path / "config.toml.bak").read_text(encoding="utf-8")


def test_shield_reports_a_broken_config_without_a_traceback(
    tmp_path, monkeypatch
) -> None:
    import subprocess
    import sys

    path = tmp_path / "config.toml"
    path.write_text(CURLY, encoding="utf-8")
    env = {
        "SHIELD_CONFIG": str(path),
        "SHIELD_HOME": str(tmp_path),
        "PATH": "/usr/bin:/bin",
    }
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            "from shield.cli import main; main()",
            "actions",
            "doctor",
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    assert done.returncode == 2
    assert "curly quotes" in done.stderr and "Traceback" not in done.stderr
