# ruff: noqa: E501
"""``shield backup`` / ``shield restore``: one encrypted file with everything
SHIELD keeps about you, that opens on macOS, Windows or Linux.

What goes in: the SHIELD folder (``~/.shield``: about-me, records, lists,
memory, actions, settings, push keys...) and the records folder if it lives
elsewhere. Databases are copied with SQLite's online backup, so a running
server doesn't matter. Left out: caches, logs, downloaded models, the
master key itself, and the private scratch folder.

Format (version 1): ``SHIELDBAK1`` | 16-byte salt | 8-byte key fingerprint |
chunks. The archive is a gzip'd tar, cut into 1 MiB chunks; each chunk is
AES-256-GCM with a key derived (HKDF-SHA256) from the master key and the
salt, a counter nonce, and "more"/"last" as associated data, so a cut-off
or reordered file is refused. Without the master key (or its recovery
code), nobody can open it.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import platform
import shutil
import sqlite3
import struct
import tarfile
import time
from pathlib import Path
from typing import Dict, List, Optional

MAGIC = b"SHIELDBAK1"
CHUNK = 1 << 20
SKIP_DIRS = {"cache", "caches", "logs", "models", "hf", "huggingface", ".private", "__pycache__", "pw-browsers",
             "tmp", ".restore", "venv", ".venv"}
SKIP_FILES = {"master.key", "key", "master.tmp"}
SKIP_SUFFIXES = (".log", ".db-wal", ".db-shm", "-journal", ".tmp", ".lock", ".pid", ".sock")
MAX_FILE = 512 << 20  # skip anything bigger (models, media) and say so


class BackupError(RuntimeError):
    pass


def _home() -> Path:
    from shield.core.paths import get_config_dir

    return get_config_dir()


def _records_dir() -> Path:
    from shield.records.store import folder

    return folder()


def _keys(salt: bytes):  # noqa: ANN202
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    from shield.security import master_key

    key = master_key.get(create=False)
    derived = HKDF(algorithm=hashes.SHA256(), length=36, salt=salt, info=b"shield backup v1").derive(key)
    return derived[:32], derived[32:], bytes.fromhex(master_key.fingerprint(key).replace("-", "") + "0" * 8)[:8]


def _is_sqlite(path: Path) -> bool:
    try:
        with open(path, "rb") as fh:
            return fh.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


def _snapshot(path: Path) -> bytes:
    src = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        dst = sqlite3.connect(":memory:")
        src.backup(dst)
        return dst.serialize()
    finally:
        src.close()


def _collect(home: Path) -> tuple:
    """([(archive name, path)], [skipped reasons])"""
    items, skipped = [], []
    roots = [("shield", home)]
    records = _records_dir()
    if records.exists() and home not in records.parents and records != home:
        roots.append(("records", records))
    for prefix, root in roots:
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".restore"))
            for name in sorted(filenames):
                path = Path(dirpath) / name
                rel = path.relative_to(root).as_posix()
                if name in SKIP_FILES or name.endswith(SKIP_SUFFIXES) or path.is_symlink():
                    continue
                size = path.stat().st_size
                if size > MAX_FILE:
                    skipped.append(f"{prefix}/{rel} ({size >> 20} MB, too big)")
                    continue
                items.append((f"{prefix}/{rel}", path))
    return items, skipped


def create(dest: Path) -> Dict:
    """Write an encrypted backup to *dest* (a file, or a folder to put one in)."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from shield.security import master_key

    if not master_key.exists():
        raise BackupError("There's no master key on this device yet, so nothing is encrypted with it.")
    home = _home()
    dest = Path(dest).expanduser()
    if dest.is_dir() or str(dest).endswith(os.sep) or (not dest.exists() and dest.suffix != ".shieldbak"):
        dest.mkdir(parents=True, exist_ok=True)
        dest = dest / f"shield-backup-{time.strftime('%Y%m%d-%H%M%S')}.shieldbak"
    if home in dest.resolve().parents:
        raise BackupError(f"Put the backup outside {home} (an external drive, say).")
    items, skipped = _collect(home)
    raw = io.BytesIO()
    manifest = {"format": 1, "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "host_os": platform.system(),
                "key": master_key.fingerprint(), "files": []}
    with tarfile.open(fileobj=raw, mode="w:gz") as tar:
        for name, path in items:
            data = _snapshot(path) if _is_sqlite(path) else path.read_bytes()
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), 0o600, int(path.stat().st_mtime)
            tar.addfile(info, io.BytesIO(data))
            manifest["files"].append({"name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        blob = json.dumps(manifest, indent=1).encode()
        info = tarfile.TarInfo("MANIFEST.json")
        info.size, info.mode = len(blob), 0o600
        tar.addfile(info, io.BytesIO(blob))
    data = raw.getvalue()
    salt = os.urandom(16)
    key, nonce_prefix, fp = _keys(salt)
    aead = AESGCM(key)
    tmp = dest.with_name(dest.name + ".part")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(MAGIC + salt + fp)
        chunks = [data[i:i + CHUNK] for i in range(0, len(data), CHUNK)] or [b""]
        for n, chunk in enumerate(chunks):
            last = n == len(chunks) - 1
            sealed = aead.encrypt(nonce_prefix + struct.pack(">Q", n), chunk, b"last" if last else b"more")
            out.write(struct.pack(">I", len(sealed)) + sealed)
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, dest)
    return {"path": dest, "files": len(items), "bytes": dest.stat().st_size, "skipped": skipped,
            "key": manifest["key"]}


def _decrypt(src: Path) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from shield.security import master_key

    with open(src, "rb") as fh:
        head = fh.read(len(MAGIC) + 24)
        if not head.startswith(MAGIC):
            raise BackupError(f"{src} isn't a SHIELD backup.")
        salt, fp = head[len(MAGIC):len(MAGIC) + 16], head[len(MAGIC) + 16:]
        if not master_key.exists():
            raise BackupError("No master key on this device. Restore it first: shield keys restore")
        key, nonce_prefix, mine = _keys(salt)
        if mine != fp:
            want = fp.hex().upper()[:8]
            raise BackupError(f"This backup was made with key {want[:4]}-{want[4:]}, but this device has "
                              f"{master_key.fingerprint()}. Restore the right key: shield keys restore")
        aead, out, n = AESGCM(key), bytearray(), 0
        while True:
            size_raw = fh.read(4)
            if len(size_raw) < 4:
                raise BackupError("The backup is cut off (incomplete copy?).")
            sealed = fh.read(struct.unpack(">I", size_raw)[0])
            nonce = nonce_prefix + struct.pack(">Q", n)
            try:
                out += aead.decrypt(nonce, sealed, b"last")
                if fh.read(1):
                    raise BackupError("The backup has extra data after its end.")
                return bytes(out)
            except BackupError:
                raise
            except Exception:  # noqa: BLE001 - not the last chunk; try as a middle one
                try:
                    out += aead.decrypt(nonce, sealed, b"more")
                except Exception:  # noqa: BLE001
                    raise BackupError("The backup is damaged or was changed.") from None
            n += 1


def inspect(src: Path) -> Dict:
    data = _decrypt(Path(src))
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        member = tar.extractfile("MANIFEST.json")
        return json.loads(member.read()) if member else {}


def _safe_members(tar: tarfile.TarFile) -> List[tarfile.TarInfo]:
    members = []
    for m in tar.getmembers():
        parts = Path(m.name).parts
        if not m.isfile() or m.name.startswith("/") or ".." in parts or not parts:
            raise BackupError(f"Refusing an unsafe entry in the backup: {m.name!r}")
        if parts[0] not in ("shield", "records") and m.name != "MANIFEST.json":
            raise BackupError(f"Unexpected entry in the backup: {m.name!r}")
        members.append(m)
    return members


def restore(src: Path, home: Optional[Path] = None) -> Dict:
    """Put a backup in place. The current SHIELD folder is moved aside first
    (``~/.shield.before-restore-<time>``), never deleted."""
    data = _decrypt(Path(src))
    home = Path(home) if home else _home()
    records = _records_dir()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    staging = home.parent / f".shield-restore-{stamp}"
    staging.mkdir(mode=0o700, parents=True)
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            members = _safe_members(tar)
            manifest = json.loads(tar.extractfile("MANIFEST.json").read())
            expected = {f["name"]: f["sha256"] for f in manifest["files"]}
            for m in members:
                if m.name == "MANIFEST.json":
                    continue
                blob = tar.extractfile(m).read()
                if hashlib.sha256(blob).hexdigest() != expected.get(m.name):
                    raise BackupError(f"{m.name} doesn't match the backup's manifest.")
                target = staging / m.name
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(blob)
        moved = []
        pairs = [(staging / "shield", home)]
        if (staging / "records").exists():
            pairs.append((staging / "records", records))
        for new, old in pairs:
            if old.exists():
                aside = old.with_name(f"{old.name}.before-restore-{stamp}")
                os.replace(old, aside)
                moved.append(str(aside))
            old.parent.mkdir(parents=True, exist_ok=True)
            if new.exists():
                os.replace(new, old)
                os.chmod(old, 0o700)
        return {"files": len(expected), "created": manifest.get("created"), "host_os": manifest.get("host_os"),
                "moved_aside": moved}
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def verify(src: Path) -> Dict:
    """Open a backup completely without changing anything: decrypt it, check
    every file against the manifest, open each database, and decrypt the
    encrypted about-me and a records number with this device's key."""
    from shield.security import master_key

    data = _decrypt(Path(src))
    report: Dict = {"files": 0, "databases": 0, "problems": [], "about_me": "not in backup",
                    "records": "not in backup", "created": "", "key": master_key.fingerprint()}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        members = _safe_members(tar)
        manifest = json.loads(tar.extractfile("MANIFEST.json").read())
        report["created"] = manifest.get("created", "")
        expected = {f["name"]: f["sha256"] for f in manifest["files"]}
        seen = set()
        for m in members:
            if m.name == "MANIFEST.json":
                continue
            blob = tar.extractfile(m).read()
            seen.add(m.name)
            report["files"] += 1
            if hashlib.sha256(blob).hexdigest() != expected.get(m.name):
                report["problems"].append(f"{m.name}: doesn't match the manifest")
                continue
            name = m.name.rsplit("/", 1)[-1]
            if blob.startswith(b"SQLite format 3\x00"):
                db = sqlite3.connect(":memory:")
                try:
                    # A WAL-mode database (header bytes 18-19 = 2) can't be opened
                    # in memory; check a copy marked as a normal (rollback) one.
                    image = bytearray(blob)
                    if image[18:20] == b"\x02\x02":
                        image[18:20] = b"\x01\x01"
                    db.deserialize(bytes(image))
                    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        report["problems"].append(f"{m.name}: database integrity check failed")
                    report["databases"] += 1
                    if name == "records.db":
                        rows = db.execute("SELECT id, number_enc FROM documents WHERE number_enc != ''").fetchall()
                        from shield.records import crypto

                        for doc_id, sealed in rows:
                            crypto.decrypt(Path("."), sealed, f"number:{doc_id}")
                        total = db.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
                        report["records"] = f"{total} documents, {len(rows)} encrypted numbers open with this key"
                except Exception as exc:  # noqa: BLE001
                    report["problems"].append(f"{m.name}: {type(exc).__name__}: {exc or 'cannot be opened with this key'}")
                finally:
                    db.close()
            elif name == "about-me.toml.enc":
                try:
                    text = master_key.open_sealed(blob, "about-me.toml").decode("utf-8")
                    report["about_me"] = f"encrypted, opens with this key ({len(text.splitlines())} lines)"
                except Exception as exc:  # noqa: BLE001
                    report["problems"].append(f"{m.name}: {exc}")
            elif name == "about-me.toml" and m.name.startswith("shield/"):
                report["about_me"] = "plain (not encrypted)"
        missing = set(expected) - seen
        for name in sorted(missing):
            report["problems"].append(f"{name}: listed in the manifest but missing")
    return report
