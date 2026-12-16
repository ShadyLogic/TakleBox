"""Offline worker-side admission primitive; not a native provider or IPC server."""

import hashlib
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from threading import Lock

MAX_WINDOW = 4096
MAX_RESERVE = 256
MAX_INPUT_TOKENS = 65536
MAX_PREPARATIONS = 256


class AdmissionStop(StrEnum):
    INVALID = "invalid"
    WINDOW = "window"
    DEADLINE = "deadline"
    STATE = "state"
    MISMATCH = "mismatch"


class AdmissionError(ValueError):
    """Fixed diagnostic, without request or token data."""

    def __init__(self, reason: AdmissionStop) -> None:
        self.reason = reason
        super().__init__(reason.value)


def _digest(value: str) -> bool:
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _positive(value: int, maximum: int) -> bool:
    return type(value) is int and 1 <= value <= maximum


@dataclass(frozen=True, slots=True)
class AdmissionTicket:
    """Exact private worker receipt; an identifier, not authorization."""

    runner_digest: str = field(repr=False)
    request_digest: str = field(repr=False)
    token_digest: str = field(repr=False)
    sequence: int
    deadline_ns: int
    input_tokens: int
    output_reserve: int
    window: int

    def __post_init__(self) -> None:
        if (
            not _digest(self.runner_digest)
            or not _digest(self.request_digest)
            or not _digest(self.token_digest)
            or not _positive(self.sequence, MAX_PREPARATIONS)
            or not _positive(self.deadline_ns, 2**63 - 1)
            or not _positive(self.input_tokens, MAX_INPUT_TOKENS)
            or not _positive(self.output_reserve, MAX_RESERVE)
            or not _positive(self.window, MAX_WINDOW)
            or self.input_tokens + self.output_reserve > self.window
        ):
            raise AdmissionError(AdmissionStop.INVALID)


@dataclass(frozen=True, slots=True)
class AdmittedBatch:
    ticket: AdmissionTicket
    tokens: tuple[int, ...] = field(repr=False)


class _State(StrEnum):
    EMPTY = "empty"
    PREPARED = "prepared"
    ADMITTED = "admitted"
    FINISHED = "finished"
    STOPPED = "stopped"


class AdmissionGate:
    """One inference turn in a trusted worker, with no native calls or queue.

    A fresh worker-owned gate is required per turn. Its deadline, runner
    identity, effective window and reserve never change. Replacement before
    admission invalidates the previous ticket. No method renews or refunds.
    The injected clock is trusted and must be monotonic in the worker domain.
    """

    def __init__(
        self,
        runner_digest: str,
        deadline_ns: int,
        window: int,
        output_reserve: int,
        *,
        clock: Callable[[], int] = time.monotonic_ns,
    ) -> None:
        if (
            not _digest(runner_digest)
            or not _positive(deadline_ns, 2**63 - 1)
            or not _positive(window, MAX_WINDOW)
            or not _positive(output_reserve, MAX_RESERVE)
            or output_reserve >= window
        ):
            raise AdmissionError(AdmissionStop.INVALID)
        self._runner_digest = runner_digest
        self._deadline_ns = deadline_ns
        self._window = window
        self._reserve = output_reserve
        self._clock = clock
        self._lock = Lock()
        self._state = _State.EMPTY
        self._sequence = 0
        self._ticket: AdmissionTicket | None = None
        self._batch: tuple[int, ...] | None = None

    def _stop(self) -> None:
        self._state = _State.STOPPED
        self._ticket = None
        self._batch = None

    def _check_deadline(self) -> None:
        if self._clock() >= self._deadline_ns:
            self._stop()
            raise AdmissionError(AdmissionStop.DEADLINE)

    def prepare(self, request_digest: str, tokens: tuple[int, ...]) -> AdmissionTicket:
        """Store a complete frozen token sequence; never evaluate it."""
        with self._lock:
            if self._state not in (_State.EMPTY, _State.PREPARED):
                raise AdmissionError(AdmissionStop.STATE)
            self._check_deadline()
            self._ticket = None
            self._batch = None
            self._state = _State.EMPTY
            self._sequence += 1
            if (
                self._sequence > MAX_PREPARATIONS
                or not _digest(request_digest)
                or type(tokens) is not tuple
                or not 1 <= len(tokens) <= MAX_INPUT_TOKENS
                or any(type(token) is not int or not 0 <= token < 2**31 for token in tokens)
            ):
                self._stop()
                raise AdmissionError(AdmissionStop.INVALID)
            if len(tokens) + self._reserve > self._window:
                self._check_deadline()
                raise AdmissionError(AdmissionStop.WINDOW)
            token_digest = hashlib.sha256(
                json.dumps(tokens, separators=(",", ":")).encode("ascii")
            ).hexdigest()
            ticket = AdmissionTicket(
                self._runner_digest,
                request_digest,
                token_digest,
                self._sequence,
                self._deadline_ns,
                len(tokens),
                self._reserve,
                self._window,
            )
            self._check_deadline()
            self._ticket = ticket
            self._batch = tokens
            self._state = _State.PREPARED
            return ticket

    def admit(self, ticket: AdmissionTicket) -> AdmittedBatch:
        """Atomically consume; return only the worker-owned frozen batch."""
        with self._lock:
            if self._state != _State.PREPARED:
                raise AdmissionError(AdmissionStop.STATE)
            if type(ticket) is not AdmissionTicket or ticket != self._ticket:
                self._stop()
                raise AdmissionError(AdmissionStop.MISMATCH)
            batch = self._batch
            stored = self._ticket
            if batch is None or stored is None:
                self._stop()
                raise AdmissionError(AdmissionStop.STATE)
            admitted = AdmittedBatch(stored, batch)
            # Linearization is the final clock sample inside this critical
            # section. Cancellation/competing admission serialize on the lock.
            self._check_deadline()
            self._state = _State.ADMITTED
            self._batch = None
            return admitted

    def cancel(self) -> None:
        """Sticky refusal, before or after admission; not proof of cleanup."""
        with self._lock:
            self._stop()

    def abort_requested(self) -> bool:
        """Native-entry/cooperative-abort predicate, not a scheduling guarantee."""
        with self._lock:
            if self._state != _State.ADMITTED:
                return True
            if self._clock() >= self._deadline_ns:
                self._stop()
                return True
            return False

    def finish(self, ticket: AdmissionTicket, output_tokens: int) -> None:
        """One on-time result gate; count every sampled token, not text length."""
        with self._lock:
            if self._state != _State.ADMITTED:
                raise AdmissionError(AdmissionStop.STATE)
            if type(ticket) is not AdmissionTicket or ticket != self._ticket:
                self._stop()
                raise AdmissionError(AdmissionStop.MISMATCH)
            if type(output_tokens) is not int or not 0 <= output_tokens <= self._reserve:
                self._stop()
                raise AdmissionError(AdmissionStop.INVALID)
            self._check_deadline()
            self._ticket = None
            self._state = _State.FINISHED
