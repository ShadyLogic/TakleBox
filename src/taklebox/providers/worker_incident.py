"""Linux crash-sticky owner lease; never an automatic reconciliation command."""

import fcntl
import os
import re
import stat
import time
from collections.abc import Callable
from pathlib import Path

from taklebox.providers.worker_supervision import CleanupEvidence

_MARKER = "unresolved-worker"


class IncidentError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("worker ownership unresolved or incident storage unavailable")


def valid_owner(owner: str) -> bool:
    return type(owner) is str and re.fullmatch(r"[0-9a-f]{64}", owner) is not None


class IncidentLease:
    """One cooperating owner on a stable, private, operator-selected directory.

    Persist an unresolved marker before acquiring a worker. Hold the directory
    lock until close. A crash, ambiguous acquisition or failed cleanup leaves
    the marker; a different owner cannot acquire it even after the lock drops.
    Any other directory entry also blocks acquisition, including a recovery
    interlock. Inspect under the exclusive lock, not just in a launcher.
    This assumes reliable local storage and trusted same-UID owner/ancestors,
    not a malicious local administrator. No automatic recovery or overwrite.
    """

    def __init__(self, directory: Path, owner: str) -> None:
        if not valid_owner(owner):
            raise IncidentError()
        self.owner = owner
        self._closed = False
        self._complete = False
        self._fd = -1
        self._identity: tuple[int, int] | None = None
        try:
            self._fd = os.open(
                directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
            )
            info = os.fstat(self._fd)
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise IncidentError()
            fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if os.listdir(self._fd):
                raise IncidentError()
            self._create_marker()
        except BaseException as error:
            self.close()
            if isinstance(error, Exception):
                raise IncidentError() from None
            raise

    def _create_marker(self) -> None:
        fd = os.open(
            _MARKER,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600,
            dir_fd=self._fd,
        )
        try:
            payload = (self.owner + "\n").encode("ascii")
            if os.write(fd, payload) != len(payload):
                raise IncidentError()
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1
            ):
                raise IncidentError()
            self._identity = (info.st_dev, info.st_ino)
            os.fsync(fd)
            os.fsync(self._fd)
        finally:
            os.close(fd)

    def _verify_marker(self) -> None:
        if set(os.listdir(self._fd)) != {_MARKER}:
            raise IncidentError()
        fd = os.open(
            _MARKER,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
            dir_fd=self._fd,
        )
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1
                or (info.st_dev, info.st_ino) != self._identity
                or os.read(fd, 66) != (self.owner + "\n").encode("ascii")
            ):
                raise IncidentError()
        finally:
            os.close(fd)

    def resolve(
        self,
        evidence: CleanupEvidence,
        deadline_ns: int,
        *,
        clock: Callable[[], int] = time.monotonic_ns,
    ) -> None:
        """Only the current trusted owner may clear after complete timely proof."""
        if (
            self._closed
            or self._complete
            or type(evidence) is not CleanupEvidence
            or not evidence.complete(self.owner)
            or type(deadline_ns) is not int
            or clock() >= deadline_ns
        ):
            raise IncidentError()
        removed = False
        try:
            self._verify_marker()
            if clock() >= deadline_ns:
                raise IncidentError()
            os.unlink(_MARKER, dir_fd=self._fd)
            removed = True
            os.fsync(self._fd)
            if clock() >= deadline_ns:
                raise IncidentError()
            self._complete = True
        except BaseException as error:
            if removed:
                # Best effort re-latch if removal/durability or time is ambiguous.
                # Storage failure requires operator containment, not another owner.
                try:
                    self._create_marker()
                except Exception:
                    pass
            if isinstance(error, Exception):
                raise IncidentError() from None
            raise

    def close(self) -> None:
        """Release the lock without erasing unresolved ownership."""
        if not self._closed:
            self._closed = True
            if self._fd >= 0:
                os.close(self._fd)
                self._fd = -1
