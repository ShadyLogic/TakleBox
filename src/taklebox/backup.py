"""Quiesced single-owner SQLite backup/restore; never overwrite a database."""

import hashlib
import json
import os
import sqlite3
import stat
import tempfile
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Any

from taklebox.core.state import StateError
from taklebox.sqlite_state import SQLITE_SCHEMA_VERSION, SQLiteStateStore

MANIFEST_VERSION = 1
MAX_BACKUP_BYTES = 64 * 1024 * 1024
MAX_BACKUP_ROWS = 16384
MAX_MANIFEST_BYTES = 256
_SUPPORTED_SCHEMAS = (1, 2, SQLITE_SCHEMA_VERSION)
_COPY_SECONDS = 10
_SIDECARS = ("-journal", "-wal", "-shm")


@dataclass(frozen=True, slots=True)
class BackupManifest:
    """Fixed manifest for one supported schema, not an authenticity proof."""

    byte_count: int
    sha256: str
    schema_version: int = SQLITE_SCHEMA_VERSION
    version: int = MANIFEST_VERSION

    def __post_init__(self) -> None:
        if (
            type(self.byte_count) is not int
            or not 1 <= self.byte_count <= MAX_BACKUP_BYTES
            or not isinstance(self.sha256, str)
            or len(self.sha256) != 64
            or any(char not in "0123456789abcdef" for char in self.sha256)
            or type(self.schema_version) is not int
            or self.schema_version not in _SUPPORTED_SCHEMAS
            or type(self.version) is not int
            or self.version != MANIFEST_VERSION
        ):
            raise StateError("invalid backup manifest")

    def encode(self) -> str:
        return json.dumps(
            [self.version, self.schema_version, self.byte_count, self.sha256],
            separators=(",", ":"),
        )

    @classmethod
    def decode(cls, text: str) -> "BackupManifest":
        try:
            if not isinstance(text, str) or len(text) > MAX_MANIFEST_BYTES or not text.isascii():
                raise StateError("invalid backup manifest")
            row: Any = json.loads(text)
            if not isinstance(row, list) or len(row) != 4:
                raise StateError("invalid backup manifest")
            manifest = cls(row[2], row[3], row[1], row[0])
            if manifest.encode() != text:
                raise StateError("noncanonical backup manifest")
            return manifest
        except Exception:
            raise StateError("invalid backup manifest") from None


def _absent(path: Path) -> bool:
    return not path.exists() and not path.is_symlink()


def _no_sidecars(path: Path) -> None:
    if any(not _absent(Path(str(path) + suffix)) for suffix in _SIDECARS):
        raise StateError("database sidecar present")


def _fresh(path: Path) -> None:
    _no_sidecars(path)
    if not _absent(path):
        raise StateError("backup destination already exists")


def _fingerprint(path: Path) -> BackupManifest:
    _no_sidecars(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= MAX_BACKUP_BYTES:
        raise StateError("invalid backup source")
    digest = hashlib.sha256()
    count = 0
    with path.open("rb") as stream:
        while chunk := stream.read(65536):
            count += len(chunk)
            if count > MAX_BACKUP_BYTES:
                raise StateError("backup exceeds byte limit")
            digest.update(chunk)
    if count != info.st_size:
        raise StateError("backup size changed")
    with closing(_readonly(path)) as db:
        _, version = _check_header(db, count)
    _no_sidecars(path)
    return BackupManifest(count, digest.hexdigest(), version)


def _readonly(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.25)


def _check_header(db: sqlite3.Connection, byte_count: int) -> tuple[int, int]:
    version: int = db.execute("PRAGMA user_version").fetchone()[0]
    if version not in _SUPPORTED_SCHEMAS:
        raise StateError("unsupported backup schema")
    if db.execute("PRAGMA journal_mode").fetchone() != ("delete",):
        raise StateError("backup requires DELETE journal mode")
    pages = db.execute("PRAGMA page_count").fetchone()[0]
    page_size: int = db.execute("PRAGMA page_size").fetchone()[0]
    if not 0 < pages * page_size == byte_count <= MAX_BACKUP_BYTES:
        raise StateError("invalid backup page size or count")
    return page_size, version


def _validate(path: Path) -> BackupManifest:
    before = _fingerprint(path)
    validation = path
    if before.schema_version != SQLITE_SCHEMA_VERSION:
        # Migrate only a disposable validation copy. The publishable artifact
        # retains its original schema and exact bytes for the matching binary.
        validation = path.with_name("validation.sqlite3")
        validation.touch(mode=0o600, exist_ok=False)
        _copy_bytes(path, validation, before.byte_count)
    with closing(SQLiteStateStore(validation)) as store:
        store._validate_backup_records(MAX_BACKUP_ROWS)
    after = _fingerprint(path)
    if before != after:
        raise StateError("backup validation changed staged bytes")
    return after


def _copy_database(source: Path, stage: Path, byte_count: int) -> None:
    deadline = monotonic() + _COPY_SECONDS
    with closing(_readonly(source)) as src, closing(sqlite3.connect(stage)) as dst:
        page_size, _ = _check_header(src, byte_count)

        def progress(status: int, remaining: int, total: int) -> None:
            if not 0 <= total * page_size <= byte_count or monotonic() > deadline:
                raise StateError("backup copy limit exceeded")

        src.backup(dst, pages=64, progress=progress, sleep=0.01)


def _copy_bytes(source: Path, stage: Path, byte_count: int) -> None:
    count = 0
    with source.open("rb") as src, stage.open("wb") as dst:
        while chunk := src.read(65536):
            count += len(chunk)
            if count > byte_count:
                raise StateError("restore copy limit exceeded")
            dst.write(chunk)
    if count != byte_count:
        raise StateError("restore source size changed")


def _publish(stage: Path, destination: Path) -> None:
    _fresh(destination)
    # Same-directory private staging plus create-only hard link prevents
    # overwriting an existing destination, including a racing file creation.
    os.link(stage, destination)


def backup_database(source: Path, destination: Path) -> BackupManifest:
    """Copy closed/quiesced supported evidence to a fresh file in a trusted directory.

    The caller must exclude all other owners/writers for the whole operation;
    sidecar checks and fingerprints detect some violations, not process locking.
    """
    try:
        _fresh(destination)
        original = _fingerprint(source)
        with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
            stage = Path(directory) / "backup.sqlite3"
            stage.touch(mode=0o600, exist_ok=False)
            _copy_database(source, stage, original.byte_count)
            manifest = _validate(stage)
            if manifest.schema_version != original.schema_version:
                raise StateError("backup schema changed")
            if _fingerprint(source) != original:
                raise StateError("backup source changed")
            _publish(stage, destination)
            return manifest
    except Exception:
        raise StateError("database backup failed") from None


def restore_database(source: Path, destination: Path, manifest: BackupManifest) -> None:
    """Verify one backup and restore identical bytes without migrating the destination."""
    try:
        _fresh(destination)
        if not isinstance(manifest, BackupManifest) or _fingerprint(source) != manifest:
            raise StateError("backup manifest mismatch")
        with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
            stage = Path(directory) / "restore.sqlite3"
            stage.touch(mode=0o600, exist_ok=False)
            _copy_bytes(source, stage, manifest.byte_count)
            if _validate(stage) != manifest or _fingerprint(source) != manifest:
                raise StateError("restore manifest mismatch")
            _publish(stage, destination)
    except Exception:
        raise StateError("database restore failed") from None
