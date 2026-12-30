# ruff: noqa: E501
"""Encrypted about-me: file, database in memory, Sam's changes, gaps. Placeholders only."""

from __future__ import annotations

import pytest

from shield.security import master_key

ABOUT = '''[me]
name = "Alex Example"

[[person]]
name = "Maya Q Example"
aliases = ["Maya"]
relation = "child_of me"

[[fact]]
who = "Maya Q Example"
attribute = "allergy"
value = "peanuts"
'''


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("SHIELD_HOME", str(h))
    monkeypatch.setenv("SHIELD_KEYFILE", str(tmp_path / "device" / "master.key"))
    master_key._cache.clear()
    from shield.ontology import live
    from shield.ontology import store as store_mod

    monkeypatch.setattr(store_mod, "_store", None)
    monkeypatch.setattr(live, "_last_stat", None)
    monkeypatch.setattr(live, "_last_check", 0.0)
    (h / "about-me.toml").write_text(ABOUT)
    assert live.refresh(force=True, notify=False) == "loaded"
    yield h
    master_key._cache.clear()


def test_encrypt_moves_everything_off_disk(home):
    from shield.ontology import aboutfile, live
    from shield.ontology.store import get_store

    assert (home / "ontology.db").exists()
    (home / "backups").mkdir()
    (home / "backups" / "about-me-20261201-120000.toml").write_text(ABOUT)
    done = aboutfile.encrypt_now()
    assert done == {"backups": 1, "database": True}
    assert not (home / "about-me.toml").exists() and not (home / "ontology.db").exists()
    assert not (home / "backups" / "about-me-20261201-120000.toml").exists()
    for f in home.rglob("*"):
        if f.is_file():
            assert b"Maya" not in f.read_bytes() and b"peanuts" not in f.read_bytes(), f
    # SHIELD still knows everything, from memory
    live._last_stat = None
    assert live.refresh(force=True, notify=False) == "loaded"
    store = get_store()
    assert str(store.db_path) == ":memory:"
    assert store.resolve("Maya").name == "Maya Q Example"
    assert aboutfile.read() == ABOUT
    with pytest.raises(RuntimeError, match="already|Both"):
        (home / "about-me.toml").write_text("x")
        aboutfile.encrypt_now()


def test_sams_changes_and_backups_stay_encrypted(home):
    from shield.ontology import aboutfile, changes

    aboutfile.encrypt_now()
    backup = changes._write(ABOUT + '\n[[fact]]\nwho = "Maya Q Example"\nattribute = "preference"\nvalue = "Blue cups"\n')
    assert backup.endswith(".toml.enc")
    assert "Blue cups" in aboutfile.read()
    assert b"Blue cups" not in aboutfile.enc_path().read_bytes()
    assert b"Maya" not in (home / "backups" / backup).read_bytes()


def test_gaps_are_encrypted_once_about_me_is(home):
    from shield.ontology import aboutfile, live

    aboutfile.encrypt_now()
    live.note_gap("What is Maya's shoe size?", "Maya Q Example", "shoe_size")
    assert b"Maya" not in live.gaps_path().read_bytes()
    assert live.gaps()[0]["who"] == "Maya Q Example"


def test_edit_command(home, monkeypatch, tmp_path):
    from click.testing import CliRunner

    from shield.cli.about_cmd import about
    from shield.ontology import aboutfile

    runner = CliRunner()
    assert runner.invoke(about, ["encrypt"]).exit_code == 0
    editor = tmp_path / "ed.sh"
    editor.write_text('#!/bin/sh\nprintf \'\\n[[fact]]\\nwho = "Maya Q Example"\\nattribute = "preference"\\nvalue = "Green"\\n\' >> "$1"\n')
    editor.chmod(0o755)
    monkeypatch.setenv("EDITOR", str(editor))
    out = runner.invoke(about, ["edit"])
    assert out.exit_code == 0, out.output
    assert "Saved and encrypted" in out.output and "Green" in aboutfile.read()
    assert list(aboutfile.private_dir().iterdir()) == []  # the plain copy is gone
    out = runner.invoke(about, ["decrypt", str(tmp_path / "plain.toml")])
    assert out.exit_code == 0 and "Green" in (tmp_path / "plain.toml").read_text()


def test_a_new_process_sees_the_encrypted_about_me(home, monkeypatch):
    """`shield plan breaks` and other commands run in their own process: the
    in-memory store must be filled from the encrypted file, not start empty."""
    from shield.ontology import aboutfile
    from shield.ontology import store as store_mod

    aboutfile.encrypt_now()
    monkeypatch.setattr(store_mod, "_store", None)  # as in a fresh `shield ...` command
    store = store_mod.get_store()
    assert str(store.db_path) == ":memory:"
    assert store.resolve("Maya").name == "Maya Q Example"
    assert store_mod.get_store() is store  # loaded once
