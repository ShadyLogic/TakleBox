"""Linux direct-child identity and reaping primitive; not a containment driver."""

import os
import signal
import subprocess


class ChildEvidenceError(RuntimeError):
    """Fixed owner-side diagnostic; no process or command details."""

    def __init__(self) -> None:
        super().__init__("owned child identity or reaping evidence unavailable")


class OwnedChild:
    """Own the sole wait/signal authority for a trusted, unreaped Popen child.

    The caller must have created the child and must not wait, poll, or signal
    through another handle while this object owns it. No arbitrary PID input.
    A pidfd identifies the leader only, never its descendants or resources.
    This object does not launch a process or authorize a worker.
    """

    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        if process.returncode is not None:
            raise ChildEvidenceError()
        self._process = process
        self._reaped = False
        self._closed = False
        try:
            self._fd = os.pidfd_open(process.pid)
        except (AttributeError, OSError):
            raise ChildEvidenceError() from None
        try:
            # The unreaped direct child cannot have its PID recycled. Verify
            # that this pidfd really is waitable by this parent.
            os.waitid(os.P_PIDFD, self._fd, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        except (AttributeError, OSError):
            os.close(self._fd)
            raise ChildEvidenceError() from None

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
