"""Explicit offline operator recovery; no execution or implicit repair."""

import hashlib
import os
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from taklebox.backup import backup_database
from taklebox.core.state import StateError, StateScope
from taklebox.sqlite_state import SQLiteStateStore, _inspection_source, recover_closed_ledger


def _sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def recover_database(
    path: Path,
    scope: StateScope,
    backup_dir: Path,
    *,
    confirm_exclusive: bool,
    apply: bool,
) -> dict[str, object]:
    """Require a stopped store, trusted directories and fresh verified backup."""
    if confirm_exclusive is not True or apply is not True:
        raise StateError("explicit recovery authorization required")
    identity = _inspection_source(path)
    if path.lstat().st_nlink != 1:
        raise StateError("recovery source has aliases")
    with closing(SQLiteStateStore(path, read_only=True)):
        pass
    if _inspection_source(path) != identity:
        raise StateError("recovery source changed")

    # Never create a directory that SQLite would interpret as a source sidecar.
    if backup_dir.resolve() in {
        Path(str(path.resolve()) + suffix) for suffix in ("-journal", "-wal", "-shm")
    }:
        raise StateError("backup destination conflicts with source")
    # Create-only private directory; retain any published evidence on failure.
    backup_dir.mkdir(mode=0o700)
    backup = backup_dir / "backup.sqlite3"
    manifest = backup_database(path, backup)
    with backup.open("rb") as source:
        if (
            os.fstat(source.fileno()).st_size != manifest.byte_count
            or hashlib.file_digest(source, "sha256").hexdigest() != manifest.sha256
        ):
            raise StateError("published backup mismatch")
        os.fsync(source.fileno())
    manifest_path = backup_dir / "manifest.json"
    fd = os.open(manifest_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as target:
        target.write(manifest.encode().encode("ascii"))
        target.flush()
        os.fsync(target.fileno())
    _sync_directory(backup_dir)
    _sync_directory(backup_dir.parent)

    pending, unresolved = recover_closed_ledger(path, scope, datetime.now(UTC), identity)
    return {
        "backup_verified": True,
        "newly_recovered_unknown": pending,
        "unresolved": unresolved,
        "scope_blocked": unresolved != 0,
        "execution_enabled": False,
    }
