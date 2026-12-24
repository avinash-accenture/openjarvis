# ruff: noqa: E501
"""shield ask uses Sam's fast answers before the model. Placeholders only."""

from __future__ import annotations

import importlib

from click.testing import CliRunner


def _seed(tmp_path, monkeypatch):
    monkeypatch.setenv("SHIELD_RECORDS_DIR", str(tmp_path / "records"))
    monkeypatch.setenv("SHIELD_KEYFILE", str(tmp_path / "keys" / "master.key"))
    from shield.records import store as records_store
    from shield.security import master_key

    master_key._cache.clear()
    monkeypatch.setattr(records_store, "_store", None)
    records_store.get_records().add("passport", whose="me", expires="2027-05-10")


def test_records_question_is_answered_without_the_model(tmp_path, monkeypatch):
    ask_mod = importlib.import_module("shield.cli.ask")

    _seed(tmp_path, monkeypatch)

    def no_model(*a, **k):
        raise AssertionError("the model was called")

    monkeypatch.setattr(ask_mod, "_run_agent", no_model)
    out = CliRunner().invoke(ask_mod.ask, ["when does my passport expire?"], obj={"quiet": True})
    assert out.exit_code == 0, out.output
    assert "Your passport expires May 10, 2027" in out.output
    out = CliRunner().invoke(ask_mod.ask, ["--json", "what's my passport number?"], obj={"quiet": True})
    assert '"fast_path": "records"' in out.output


def test_direct_mode_skips_it(tmp_path, monkeypatch):
    ask_mod = importlib.import_module("shield.cli.ask")

    _seed(tmp_path, monkeypatch)
    called = []
    monkeypatch.setattr(ask_mod, "_quick_answer", lambda q: called.append(q))
    CliRunner().invoke(ask_mod.ask, ["--agent", "", "when does my passport expire?"], obj={"quiet": True})
    assert called == []
