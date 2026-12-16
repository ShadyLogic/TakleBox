"""Explicit offline recovery and reviewed reconciliation; no execution."""

import hashlib
import os
import stat
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from taklebox._state_codec import decode_reconciliation, encode_reconciliation
from taklebox.backup import backup_database
from taklebox.core.state import ReconciliationRecord, StateError, StateScope
from taklebox.sqlite_state import (
    SQLiteStateStore,
    _inspection_source,
    reconcile_closed_ledger,
    recover_closed_ledger,
)

MAX_REVIEW_BYTES = 64 * 1024


def _sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _verified_backup(path: Path, backup_dir: Path) -> tuple[int, int, int, int, int]:
    """Shared existing-only, private, durable backup boundary."""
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
    return identity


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
    identity = _verified_backup(path, backup_dir)
    pending, unresolved = recover_closed_ledger(path, scope, datetime.now(UTC), identity)
    return {
        "backup_verified": True,
        "newly_recovered_unknown": pending,
        "unresolved": unresolved,
        "scope_blocked": unresolved != 0,
        "execution_enabled": False,
    }


def _review_identity(info: os.stat_result) -> tuple[int, int, int, int, int]:
    if (
        not stat.S_ISREG(info.st_mode)
        or stat.S_IMODE(info.st_mode) not in (0o400, 0o600)
        or info.st_uid != os.geteuid()
        or info.st_nlink != 1
        or not 1 <= info.st_size <= MAX_REVIEW_BYTES
    ):
        raise StateError("invalid private review file")
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _read_review(path: Path) -> ReconciliationRecord:
    try:
        identity = _review_identity(path.lstat())
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if _review_identity(os.fstat(fd)) != identity:
                raise StateError("review source changed")
            with os.fdopen(fd, "rb", closefd=False) as source:
                data = source.read(MAX_REVIEW_BYTES + 1)
            if len(data) != identity[2] or _review_identity(os.fstat(fd)) != identity:
                raise StateError("review source changed")
        finally:
            os.close(fd)
        if _review_identity(path.lstat()) != identity:
            raise StateError("review source changed")
        text = data.decode("ascii")
        record = decode_reconciliation(text)
        if encode_reconciliation(record) != text or record.reviewed_at > datetime.now(UTC):
            raise StateError("invalid canonical review")
        return record
    except Exception:
        raise StateError("invalid private review file") from None


def reconcile_database(
    path: Path,
    scope: StateScope,
    backup_dir: Path,
    review_path: Path,
    *,
    confirm_exclusive: bool,
    confirm_reviewed: bool,
    apply: bool,
) -> dict[str, object]:
    """Apply an explicitly reviewed local record, never acquire evidence or retry."""
    if confirm_exclusive is not True or confirm_reviewed is not True or apply is not True:
        raise StateError("explicit reconciliation authorization required")
    record = _read_review(review_path)
    if record.scope != scope:
        raise StateError("review scope mismatch")
    identity = _verified_backup(path, backup_dir)
    version = reconcile_closed_ledger(path, record, identity)
    return {
        "backup_verified": True,
        "reconciled": 1,
        "state_version": version,
        "scope_blocked": False,
        "execution_enabled": False,
    }
