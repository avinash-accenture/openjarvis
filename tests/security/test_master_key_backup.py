# ruff: noqa: E501
"""Master key, recovery code, encrypted backup and restore. Placeholders only."""

from __future__ import annotations

import os
import sqlite3
import stat

import pytest
from click.testing import CliRunner

from shield.security import backup, master_key


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("SHIELD_HOME", str(h))
    monkeypatch.setenv("SHIELD_KEYFILE", str(tmp_path / "device" / "master.key"))
    monkeypatch.delenv("SHIELD_RECORDS_DIR", raising=False)
    master_key._cache.clear()
    from shield.records import store as store_mod

    monkeypatch.setattr(store_mod, "_store", None)
    yield h
    master_key._cache.clear()


def test_recovery_code_round_trip_and_typos(home):
    key = master_key.get()
    code = master_key.recovery_code(key)
    assert len(code.split("-")) == 14 and all(len(g) == 4 for g in code.split("-"))
    assert master_key.parse_recovery_code(code) == key
    assert master_key.parse_recovery_code(code.lower().replace("-", " ")) == key
    wrong = ("B" if code[0] != "B" else "C") + code[1:]
    with pytest.raises(ValueError, match="typo"):
        master_key.parse_recovery_code(wrong)
    with pytest.raises(ValueError, match="56"):
        master_key.parse_recovery_code(code[:-5])
    assert stat.S_IMODE(os.stat(os.environ["SHIELD_KEYFILE"]).st_mode) == 0o600


def test_restore_refuses_to_replace_a_different_key(home, tmp_path, monkeypatch):
    key = master_key.get()
    code = master_key.recovery_code(key)
    other = master_key.recovery_code(os.urandom(32))
    with pytest.raises(master_key.KeyError_, match="different key"):
        master_key.restore(other)
    assert master_key.get() == key
    # a new device: no key until the code is entered
    monkeypatch.setenv("SHIELD_KEYFILE", str(tmp_path / "new-device" / "master.key"))
    master_key._cache.clear()
    assert not master_key.exists()
    master_key.restore(code)
    assert master_key.get() == key and master_key.fingerprint() == master_key.fingerprint(key)


def _fill(home):
    from shield.records.store import get_records

    get_records().add("passport", whose="me", expires="2029-01-01", number="Z7654321")
    (home / "config.toml").write_text("[server]\nport = 8000\n")
    (home / "about-me.toml").write_text('[me]\nname = "Alex Example"\n')
    db = sqlite3.connect(home / "lists.db")
    db.execute("PRAGMA journal_mode=WAL")  # like SHIELD's own databases
    db.execute("CREATE TABLE items (name TEXT)")
    db.execute("INSERT INTO items VALUES ('milk')")
    db.commit()  # left open, like a running server
    (home / "logs").mkdir()
    (home / "logs" / "server.log").write_text("noise")
    return db


def test_backup_and_restore_on_a_new_device(home, tmp_path, monkeypatch):
    db = _fill(home)
    code = master_key.recovery_code(master_key.get())
    out = backup.create(tmp_path / "drive")
    path = out["path"]
    raw = path.read_bytes()
    assert raw.startswith(b"SHIELDBAK1")
    for secret in (b"Alex Example", b"milk", b"port = 8000"):
        assert secret not in raw
    names = {f["name"] for f in backup.inspect(path)["files"]}
    assert {"shield/config.toml", "shield/about-me.toml", "shield/lists.db", "shield/records/records.db"} <= names
    assert not any("logs" in n or n.endswith("master.key") for n in names)
    db.close()

    # new machine: empty home, no key
    new_home = tmp_path / "newmac"
    monkeypatch.setenv("SHIELD_HOME", str(new_home))
    monkeypatch.setenv("SHIELD_KEYFILE", str(tmp_path / "newmac-key" / "master.key"))
    master_key._cache.clear()
    with pytest.raises(backup.BackupError, match="No master key"):
        backup.inspect(path)
    master_key.restore(code)
    done = backup.restore(path)
    assert done["files"] == len(names)
    assert (new_home / "about-me.toml").read_text() == '[me]\nname = "Alex Example"\n'
    assert sqlite3.connect(new_home / "lists.db").execute("SELECT name FROM items").fetchall() == [("milk",)]
    from shield.records import store as store_mod

    monkeypatch.setattr(store_mod, "_store", None)
    records = store_mod.get_records()
    assert records.reveal(records.documents()[0].id)["number"] == "Z7654321"


def test_restore_keeps_the_old_folder_and_refuses_damage(home, tmp_path):
    _fill(home).close()
    path = backup.create(tmp_path / "drive")["path"]
    (home / "about-me.toml").write_text("changed later")
    done = backup.restore(path)
    aside = done["moved_aside"][0]
    assert (tmp_path / aside.split("/")[-1] / "about-me.toml").read_text() == "changed later"
    assert (home / "about-me.toml").read_text().startswith("[me]")
    # damaged, cut off, or the wrong key
    data = bytearray(path.read_bytes())
    data[60] ^= 1
    (tmp_path / "bad.shieldbak").write_bytes(bytes(data))
    with pytest.raises(backup.BackupError, match="damaged"):
        backup.inspect(tmp_path / "bad.shieldbak")
    (tmp_path / "cut.shieldbak").write_bytes(path.read_bytes()[:-10])
    with pytest.raises(backup.BackupError):
        backup.inspect(tmp_path / "cut.shieldbak")
    master_key.restore(master_key.recovery_code(os.urandom(32)), replace=True)
    with pytest.raises(backup.BackupError, match="made with key"):
        backup.inspect(path)


def test_backup_must_go_outside_the_folder(home):
    _fill(home).close()
    with pytest.raises(backup.BackupError, match="outside"):
        backup.create(home / "backups")


def test_cli(home, tmp_path):
    from shield.cli.keys_cmd import backup_cmd, keys

    runner = CliRunner()
    _fill(home).close()
    assert "Fingerprint" in runner.invoke(keys, ["status"]).output
    shown = runner.invoke(keys, ["recovery"], input="y\n").output
    assert master_key.recovery_code() in shown
    assert master_key.recovery_code() not in runner.invoke(keys, ["recovery"], input="n\n").output
    out = runner.invoke(backup_cmd, [str(tmp_path / "drive")])
    assert out.exit_code == 0 and "Backup:" in out.output


def test_verify_and_key_check(home, tmp_path):
    from shield.cli.keys_cmd import backup_cmd, keys
    from shield.ontology import aboutfile

    _fill(home).close()
    aboutfile.encrypt_now()
    path = backup.create(tmp_path / "drive")["path"]
    assert path.parent == tmp_path / "drive" and path.suffix == ".shieldbak"  # a new folder, not a file
    report = backup.verify(path)
    assert report["problems"] == [] and report["databases"] >= 2
    assert report["about_me"].startswith("encrypted, opens") and "1 encrypted numbers" in report["records"]
    before = sorted(p.name for p in home.iterdir())
    runner = CliRunner()
    out = runner.invoke(backup_cmd, ["--verify", str(tmp_path / "drive")])
    assert out.exit_code == 0 and "OK: this backup restores" in out.output, out.output
    assert sorted(p.name for p in home.iterdir()) == before  # nothing changed
    assert "Matches" in runner.invoke(keys, ["check"], input=master_key.recovery_code() + "\n").output
    wrong = runner.invoke(keys, ["check"], input=master_key.recovery_code(os.urandom(32)) + "\n")
    assert wrong.exit_code != 0 and "Doesn't match" in wrong.output
