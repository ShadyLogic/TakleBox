"""Independent trusted owner policy; no service or model launcher."""

import time
from collections.abc import Callable

from taklebox.providers.worker_incident import IncidentLease
from taklebox.providers.worker_supervision import (
    MAX_CLEANUP_NS,
    CleanupState,
    CleanupSupervisor,
    OwnedWorker,
)

HEARTBEAT_NS = 500_000_000
MAX_SESSION_NS = 900_000_000_000
POLL_SECONDS = 0.02


class OwnerError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("containment owner unavailable or unresolved")


class OwnerWatchdog:
    """Run in the trusted owner process, independent of executor event loop.

    Caller owns a private lifetime channel. An EOF or stale heartbeat closes
    acceptance and begins the same fixed cleanup policy. No heartbeat renews
    a work/session deadline. The durable lease is acquired before any launch.
    Only the service main owns escalation and incident resolution.
    """

    def __init__(
        self,
        lease: IncidentLease,
        worker: OwnedWorker,
        work_deadline_ns: int,
        session_deadline_ns: int,
        close_results: Callable[[], None],
        close_transport: Callable[[], None],
        *,
        clock: Callable[[], int] = time.monotonic_ns,
        boot_ceiling_ns: int | None = None,
        boottime: Callable[[], int] | None = None,
    ) -> None:
        self._lease = lease
        self._clock = clock
        self._boottime = boottime or (lambda: time.clock_gettime_ns(time.CLOCK_BOOTTIME))
        start = clock()
        boot_start = self._boottime()
        if (
            not 0 < start < work_deadline_ns <= session_deadline_ns - MAX_CLEANUP_NS
            or session_deadline_ns - start > MAX_SESSION_NS
        ):
            raise OwnerError()
        self._boot_ceiling = boot_start + session_deadline_ns - start
        if boot_ceiling_ns is not None:
            self._boot_ceiling = min(self._boot_ceiling, boot_ceiling_ns)
            if self._boot_ceiling <= boot_start + MAX_CLEANUP_NS:
                raise OwnerError()
        self._last_heartbeat = start
        self._heartbeat_deadline = min(start + HEARTBEAT_NS, work_deadline_ns)
        self._work_deadline = work_deadline_ns
        self.supervisor = CleanupSupervisor(
            lease.owner,
            work_deadline_ns,
            session_deadline_ns,
            worker,
            close_results,
            close_transport,
            clock=clock,
        )
        self._finalized = False
        self._blocked = False

    @property
    def blocked(self) -> bool:
        return self._blocked or self.supervisor.state == CleanupState.BLOCKED

    def heartbeat(self, sent_ns: int | None = None) -> None:
        """Only the trusted executor lifetime channel can call this."""
        if self.poll() != CleanupState.ACTIVE:
            raise OwnerError()
        now = self._clock()
        if now >= self._heartbeat_deadline:
            self.supervisor.stop(self._heartbeat_deadline)
            raise OwnerError()
        sent = now if sent_ns is None else sent_ns
        if not self._last_heartbeat <= sent <= now or now >= sent + HEARTBEAT_NS:
            self.lost_executor()
            raise OwnerError()
        self._last_heartbeat = sent
        self._heartbeat_deadline = min(sent + HEARTBEAT_NS, self._work_deadline)

    def lost_executor(self) -> None:
        # Last heartbeat is a conservative lower bound on disconnect time.
        now = self._clock()
        self.supervisor.stop(min(now, self._last_heartbeat))

    def stop(self) -> None:
        self.supervisor.stop()

    def poll(self) -> CleanupState:
        if self._blocked:
            return CleanupState.BLOCKED
        if self._finalized:
            return CleanupState.CLEAN
        now = self._clock()
        boot_now = self._boottime()
        if boot_now >= self._boot_ceiling:
            # Monotonic may have stopped across suspend. No claim of timely
            # cleanup; block and require manager fallback/reconciliation.
            self.supervisor.stop(min(now, self._work_deadline))
            self._blocked = True
            return CleanupState.BLOCKED
        if self.supervisor.state == CleanupState.ACTIVE:
            if now >= self._heartbeat_deadline:
                self.supervisor.stop(self._heartbeat_deadline)
            elif boot_now >= self._boot_ceiling - MAX_CLEANUP_NS:
                self.supervisor.stop()
        state = self.supervisor.poll()
        if state == CleanupState.CLEAN and not self._finalized:
            evidence = self.supervisor.clean_evidence
            if evidence is None or self._boottime() >= self._boot_ceiling:
                self._blocked = True
                return CleanupState.BLOCKED
            try:
                self._lease.resolve(
                    evidence, self.supervisor.cleanup_deadline_ns, clock=self._clock
                )
            except Exception:
                self._blocked = True
                return CleanupState.BLOCKED
            self._finalized = True
        return state
