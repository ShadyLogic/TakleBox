"""Offline owner-side cleanup policy; no OS containment driver or worker launch."""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

MAX_CLEANUP_NS = 5_000_000_000
ABORT_GRACE_NS = 1_000_000_000
TERM_GRACE_NS = 3_000_000_000


class CleanupState(StrEnum):
    ACTIVE = "active"
    ABORT = "abort"
    TERMINATE = "terminate"
    KILL = "kill"
    CLEAN = "clean"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class CleanupEvidence:
    """Trusted owner observation, never a worker acknowledgement."""

    owner_id: str = field(repr=False)
    leader_reaped: bool
    descendants_empty: bool
    descriptors_closed: bool
    listeners_absent: bool
    work_stopped: bool

    def complete(self, owner_id: str) -> bool:
        return self.owner_id == owner_id and all(
            value is True
            for value in (
                self.leader_reaped,
                self.descendants_empty,
                self.descriptors_closed,
                self.listeners_absent,
                self.work_stopped,
            )
        )


class OwnedWorker(Protocol):
    """Trusted nonblocking driver for exactly one verified owned incarnation.

    Calls must be bounded and nonblocking. Observation must come from the
    owner/OS, never from model or worker claims. ProcessWorker implements this contract.
    """

    def request_abort(self) -> None: ...

    def terminate(self) -> None: ...

    def kill(self) -> None: ...

    def observe(self) -> CleanupEvidence: ...


class CleanupSupervisor:
    """Single-owner polling state machine; terminal BLOCKED forbids reuse.

    Close result acceptance first; close transport; independently request
    abort, escalate, and require complete owner evidence before the fixed
    cleanup deadline. The caller must poll independently of worker progress.
    This is a policy model, not a wall-clock/process containment proof.
    """

    def __init__(
        self,
        owner_id: str,
        work_deadline_ns: int,
        session_deadline_ns: int,
        worker: OwnedWorker,
        close_results: Callable[[], None],
        close_transport: Callable[[], None],
        *,
        clock: Callable[[], int] = time.monotonic_ns,
    ) -> None:
        if (
            not owner_id
            or type(work_deadline_ns) is not int
            or type(session_deadline_ns) is not int
            or not 0 < work_deadline_ns <= session_deadline_ns < 2**63
        ):
            raise ValueError("invalid cleanup configuration")
        self._owner_id = owner_id
        self._work_deadline = work_deadline_ns
        self._session_deadline = session_deadline_ns
        self._worker = worker
        self._close_results = close_results
        self._close_transport = close_transport
        self._clock = clock
        self._state = CleanupState.ACTIVE
        self._start = 0
        self._deadline = 0
        self._fault = False
        self._evidence: CleanupEvidence | None = None

    @property
    def state(self) -> CleanupState:
        return self._state

    @property
    def cleanup_deadline_ns(self) -> int:
        return self._deadline

    @property
    def clean_evidence(self) -> CleanupEvidence | None:
        return self._evidence if self._state == CleanupState.CLEAN else None

    def _call(self, action: Callable[[], None]) -> None:
        try:
            action()
        except Exception:
            self._fault = True

    def stop(self, trigger_ns: int | None = None) -> CleanupState:
        """Begin disposal on any exit, including successful result or refusal."""
        if self._state != CleanupState.ACTIVE:
            return self._state
        now = self._clock()
        if trigger_ns is not None and (type(trigger_ns) is not int or not 0 < trigger_ns <= now):
            raise ValueError("invalid cleanup trigger")
        self._start = min(now, self._work_deadline, now if trigger_ns is None else trigger_ns)
        self._deadline = min(self._start + MAX_CLEANUP_NS, self._session_deadline)
        self._state = CleanupState.ABORT
        self._call(self._close_results)
        self._call(self._close_transport)
        if self._clock() >= self._deadline:
            self._state = CleanupState.BLOCKED
            return self._state
        self._call(self._worker.request_abort)
        return self.poll()

    def poll(self) -> CleanupState:
        """Observe/advance without extending the original cleanup deadline."""
        if self._state == CleanupState.ACTIVE:
            if self._clock() >= self._work_deadline:
                return self.stop()
            return self._state
        if self._state in (CleanupState.CLEAN, CleanupState.BLOCKED):
            return self._state
        if self._clock() >= self._deadline:
            self._state = CleanupState.BLOCKED
            return self._state
        try:
            evidence = self._worker.observe()
            if type(evidence) is not CleanupEvidence or evidence.owner_id != self._owner_id:
                self._fault = True
            elif evidence.complete(self._owner_id):
                if not self._fault and self._clock() < self._deadline:
                    self._evidence = evidence
                    self._state = CleanupState.CLEAN
                else:
                    self._state = CleanupState.BLOCKED
                return self._state
        except Exception:
            self._fault = True
        now = self._clock()
        if now >= self._deadline:
            self._state = CleanupState.BLOCKED
            return self._state
        if self._state != CleanupState.KILL and (
            now >= self._start + TERM_GRACE_NS or now >= self._deadline - ABORT_GRACE_NS
        ):
            self._state = CleanupState.KILL
            self._call(self._worker.kill)
        elif self._state == CleanupState.ABORT and now >= self._start + ABORT_GRACE_NS:
            self._state = CleanupState.TERMINATE
            self._call(self._worker.terminate)
        if self._clock() >= self._deadline:
            self._state = CleanupState.BLOCKED
        return self._state
