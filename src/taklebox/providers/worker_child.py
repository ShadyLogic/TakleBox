"""Linux direct-child identity and reaping primitive; not a containment driver."""

import os
import signal
import subprocess
from enum import StrEnum


class ChildCheck(StrEnum):
    UNSPECIFIED = "unspecified"
    PIDFD_OPEN = "pidfd-open"
    PIDFD_WAIT = "pidfd-wait"


class ChildEvidenceError(RuntimeError):
    """Fixed owner-side diagnostic; no process or command details."""

    def __init__(self, check: ChildCheck = ChildCheck.UNSPECIFIED) -> None:
        super().__init__("owned child identity or reaping evidence unavailable")
        self.check = check


def require_owner_runtime() -> None:
    """Check the actual owner interpreter before acquiring any worker.

    Symbol availability and a self pidfd check are prerequisites only, not
    proof of direct-child signaling, reaping or containment on this host.
    """
    if not all(
        callable(getattr(module, name, None))
        for module, name in (
            (os, "pidfd_open"),
            (os, "waitid"),
            (signal, "pidfd_send_signal"),
        )
    ):
        raise ChildEvidenceError()
    for name in (
        "P_PIDFD",
        "WEXITED",
        "WNOHANG",
        "WNOWAIT",
        "CLD_EXITED",
        "CLD_KILLED",
        "CLD_DUMPED",
    ):
        value = getattr(os, name, None)
        if not isinstance(value, int) or isinstance(value, bool):
            raise ChildEvidenceError()
    try:
        fd = os.pidfd_open(os.getpid())
        os.close(fd)
    except OSError:
        raise ChildEvidenceError() from None


class OwnedChild:
    """Own the sole wait/signal authority for a trusted, unreaped Popen child.

    The caller must have created the child and must not wait, poll, or signal
    through another handle while this object owns it. No arbitrary PID input.
    A pidfd identifies the leader only, never its descendants or resources.
    This object does not launch a process or authorize a worker.
    """

    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        if process.returncode is not None:
            raise ChildEvidenceError(ChildCheck.PIDFD_OPEN)
        self._process = process
        self._reaped = False
        self._closed = False
        try:
            self._fd = os.pidfd_open(process.pid)
        except (AttributeError, OSError):
            raise ChildEvidenceError(ChildCheck.PIDFD_OPEN) from None
        try:
            # The unreaped direct child cannot have its PID recycled. Verify
            # that this pidfd really is waitable by this parent.
            os.waitid(os.P_PIDFD, self._fd, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        except (AttributeError, OSError):
            os.close(self._fd)
            raise ChildEvidenceError(ChildCheck.PIDFD_WAIT) from None

    @property
    def reaped(self) -> bool:
        return self._reaped

    def live_pid(self) -> int:
        """Return only the live, unreaped direct child pinned by this owner."""
        if self._reaped or self._closed or self._process.returncode is not None:
            raise ChildEvidenceError()
        try:
            if os.waitid(os.P_PIDFD, self._fd, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
                raise ChildEvidenceError()
        except (AttributeError, OSError):
            raise ChildEvidenceError() from None
        return self._process.pid

    def _signal(self, sig: signal.Signals) -> None:
        if self._reaped:
            return
        if self._closed or self._process.returncode is not None:
            raise ChildEvidenceError()
        try:
            signal.pidfd_send_signal(self._fd, sig)
        except ProcessLookupError:
            # Exit racing a signal is not reaping evidence.
            return
        except (AttributeError, OSError):
            raise ChildEvidenceError() from None

    def stop_fixture(self) -> None:
        """Stop only the gated synthetic descendant case under the trusted owner."""
        self._signal(signal.SIGSTOP)

    def terminate(self) -> None:
        self._signal(signal.SIGTERM)

    def kill(self) -> None:
        self._signal(signal.SIGKILL)

    def reap_if_exited(self) -> bool:
        """Nonblocking exit observation followed by exclusive direct-child reap."""
        if self._reaped:
            return True
        if self._closed or self._process.returncode is not None:
            raise ChildEvidenceError()
        try:
            status = os.waitid(os.P_PIDFD, self._fd, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            if status is None:
                return False
            if status.si_pid != self._process.pid:
                raise ChildEvidenceError()
            if status.si_code == os.CLD_EXITED:
                expected = status.si_status
            elif status.si_code in (os.CLD_KILLED, os.CLD_DUMPED):
                expected = -status.si_status
            else:
                raise ChildEvidenceError()
            if self._process.poll() != expected:
                raise ChildEvidenceError()
        except (AttributeError, OSError):
            raise ChildEvidenceError() from None
        self._reaped = True
        return True

    def close(self) -> None:
        """Do not silently abandon an unreaped child or claim cleanup."""
        if not self._reaped:
            raise ChildEvidenceError()
        if not self._closed:
            self._closed = True
            os.close(self._fd)
