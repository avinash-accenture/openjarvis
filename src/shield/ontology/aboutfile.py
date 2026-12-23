# ruff: noqa: E501
"""Reading and writing about-me, plain or encrypted.

Once you run ``shield about encrypt``, ``~/.shield/about-me.toml`` is
replaced by ``about-me.toml.enc`` (AES-256-GCM, the master key), and:

- you edit it with ``shield about edit`` (a private copy opens in your
  editor and is encrypted again and wiped when you close it);
- the about-me database is kept in memory only, rebuilt from the encrypted
  file when SHIELD starts (it holds the same details, so it isn't left on
  disk either);
- Sam's changes and their backups are written encrypted.

Everything else reads through ``read()`` and writes through ``write()``.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Optional

CONTEXT = "about-me.toml"


def plain_path() -> Path:
    from shield.ontology.importer import about_path

    return about_path()


def enc_path() -> Path:
    return plain_path().with_name("about-me.toml.enc")


def encrypted() -> bool:
    return enc_path().exists()


def current_path() -> Path:
    """The file to watch and load: the encrypted one if there is one."""
    return enc_path() if encrypted() else plain_path()


def private_dir() -> Path:
    """A folder only you can open, for the moments a plain copy must exist."""
    from shield.core.paths import get_config_dir

    path = get_config_dir() / ".private"
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def read(path: Optional[Path] = None) -> str:
    """The text of about-me (decrypted if it's the .enc file)."""
    path = Path(path) if path else current_path()
    if path.suffix == ".enc":
        from shield.security import master_key

        return master_key.open_sealed(path.read_bytes(), CONTEXT).decode("utf-8")
    return path.read_text(encoding="utf-8")


def _atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def write(text: str) -> Path:
    """Replace about-me with *text*, encrypted if it's encrypted now."""
    if encrypted():
        from shield.security import master_key

        _atomic(enc_path(), master_key.seal(text.encode("utf-8"), CONTEXT))
        return enc_path()
    _atomic(plain_path(), text.encode("utf-8"))
    return plain_path()


def backup_bytes(text: str) -> tuple:
    """(suffix, bytes) for a backup copy: encrypted when about-me is."""
    if encrypted():
        from shield.security import master_key

        return ".toml.enc", master_key.seal(text.encode("utf-8"), CONTEXT)
    return ".toml", text.encode("utf-8")


def wipe(path: Path) -> None:
    """Overwrite a file with random bytes, then delete it. (On SSDs this is
    best effort; FileVault is what protects deleted blocks.)"""
    try:
        size = path.stat().st_size
        with open(path, "r+b") as fh:
            fh.write(os.urandom(max(size, 1)))
            fh.flush()
            os.fsync(fh.fileno())
    except OSError:
        pass
    path.unlink(missing_ok=True)


def encrypt_now() -> dict:
    """Plain about-me.toml (and its backups and on-disk database) → encrypted."""
    from shield.core.paths import get_config_dir
    from shield.security import master_key

    plain = plain_path()
    if encrypted():
        if plain.exists():
            raise RuntimeError(f"Both {plain.name} and {enc_path().name} exist. Move one aside first.")
        return {"already": True}
    if not plain.exists():
        raise RuntimeError(f"No {plain} to encrypt.")
    text = plain.read_text(encoding="utf-8")
    sealed = master_key.seal(text.encode("utf-8"), CONTEXT)
    if master_key.open_sealed(sealed, CONTEXT).decode("utf-8") != text:
        raise RuntimeError("Encryption check failed; nothing was changed.")
    _atomic(enc_path(), sealed)
    wipe(plain)
    done = {"backups": 0, "database": False}
    backups = get_config_dir() / "backups"
    for old in sorted(backups.glob("about-me-*.toml")) if backups.exists() else []:
        _atomic(old.with_name(old.name + ".enc"), master_key.seal(old.read_bytes(), CONTEXT))
        wipe(old)
        done["backups"] += 1
    db = get_config_dir() / "ontology.db"
    if db.exists():
        from shield.ontology import store as store_mod

        if store_mod._store is not None:
            store_mod._store.close()
            store_mod._store = None
        for extra in (db, db.with_name("ontology.db-wal"), db.with_name("ontology.db-shm")):
            if extra.exists():
                wipe(extra)
        done["database"] = True
    return done


def decrypt_to(dest: Path) -> Path:
    """Write a plain copy of the encrypted about-me to *dest* (mode 600)."""
    dest = Path(dest)
    if dest.exists():
        raise RuntimeError(f"{dest} already exists.")
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(read())
    return dest


def scratch_dir(prefix: str):  # noqa: ANN201
    """A temporary folder inside the private folder (not the system /tmp)."""
    return tempfile.TemporaryDirectory(prefix=prefix, dir=private_dir())
