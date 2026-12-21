# ruff: noqa: E501
"""A server started before a `git pull` is told apart from a current one."""

import json
import os

from shield.core import code_version


def test_stale_server_is_spotted(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIELD_HOME", str(tmp_path))
    assert code_version.stale_server() is None  # nothing recorded
    code_version.record_server_start()
    assert code_version.stale_server() is None  # same code, this process is "the server"
    path = tmp_path / "run" / "server-code.json"
    recorded = json.loads(path.read_text())
    recorded["code"] = "1"
    path.write_text(json.dumps(recorded))
    assert "Restart it" in code_version.stale_server()
    recorded["pid"] = 2 ** 22 + 12345  # not running: nothing to say
    path.write_text(json.dumps(recorded))
    assert code_version.stale_server() is None
    assert os.stat(path).st_mode & 0o777 == 0o600
