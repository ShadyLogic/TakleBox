"""Run-owned resource reservations and stop guards; no inference or dispatch."""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import NoReturn

from taklebox.core.contracts import TokenUsage


class BudgetStop(StrEnum):
    CANCELLED = "cancelled"
    DEADLINE = "deadline"
    CLOCK = "clock"
    TURNS = "turns"
    PROPOSALS = "proposals"
    DISPATCHES = "dispatches"
    ERRORS = "errors"
    TOKENS = "tokens"
    TOKEN_BOUND = "token_bound"
    INVALID_USAGE = "invalid_usage"
    CONTEXT_BYTES = "context_bytes"
    RESULT_BYTES = "result_bytes"
    RATE = "rate"
    INVALID_SEQUENCE = "invalid_sequence"
    DISPATCH_FAILED = "dispatch_failed"


class BudgetError(RuntimeError):
    """Terminal budget refusal with a sanitized, machine-readable reason."""

    def __init__(self, reason: BudgetStop) -> None:
        self.reason = reason
        super().__init__(reason.value)


def _integer(value: int, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def _duration(value: float, low: float, high: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high


@dataclass(frozen=True, slots=True)
class BudgetLimits:
    max_turns: int = 9
    max_proposals: int = 8
    max_dispatches: int = 8
    max_consecutive_errors: int = 3
    max_total_tokens: int = 32768
    max_output_tokens: int = 1024
    max_context_bytes: int = 65536
    max_result_bytes: int = 65536
    max_duration: float = 60
    request_timeout: float = 15
    min_dispatch_interval: float = 0.25

    def __post_init__(self) -> None:
        for value, low, high in (
            (self.max_turns, 1, 256),
            (self.max_proposals, 0, 1024),
            (self.max_dispatches, 0, 100),
            (self.max_consecutive_errors, 1, 100),
            (self.max_total_tokens, 1, 1048576),
            (self.max_output_tokens, 1, 32768),
            (self.max_context_bytes, 1, 1048576),
            (self.max_result_bytes, 1, 1048576),
        ):
            if not _integer(value, low, high):
                raise ValueError("invalid integer budget limit")
        if not (
            _duration(self.max_duration, 0.001, 3600)
            and _duration(self.request_timeout, 0.001, 300)
            and _duration(self.min_dispatch_interval, 0.001, 300)
        ):
            raise ValueError("invalid time budget limit")


_DEFAULT_LIMITS = BudgetLimits()


@dataclass(frozen=True, slots=True)
class BudgetUsage:
    turns: int
    proposals: int
    dispatches: int
    consecutive_errors: int
    reserved_input_tokens: int
    reserved_output_tokens: int
    stop: BudgetStop | None

    @property
    def reserved_tokens(self) -> int:
        return self.reserved_input_tokens + self.reserved_output_tokens


class RunBudget:
    """One serial run owner; sticky stops, no refunds, no automatic waiting."""

    def __init__(
        self,
        deadline: float,
        limits: BudgetLimits = _DEFAULT_LIMITS,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if (
            isinstance(deadline, bool)
            or not isinstance(deadline, (float, int))
            or not math.isfinite(deadline)
        ):
            raise ValueError("invalid run deadline")
        self._limits = limits
        self._clock = clock
        self._last_time: float | None = None
        self._stop: BudgetStop | None = None
        self._turns = 0
        self._proposals = 0
        self._pending_proposal = False
        self._dispatches = 0
        self._errors = 0
        self._input = 0
        self._output = 0
        self._last_dispatch: float | None = None
        self._active: str | None = None
        self._operation_deadline: float | None = None
        self._reservation: tuple[int, int] | None = None
        now = self._now()
        self._deadline = min(deadline, now + limits.max_duration)
        if now >= self._deadline:
            self._fail(BudgetStop.DEADLINE)

    @property
    def deadline(self) -> float:
        return self._deadline

    def usage(self) -> BudgetUsage:
        return BudgetUsage(
            self._turns,
            self._proposals,
            self._dispatches,
            self._errors,
            self._input,
            self._output,
            self._stop,
        )

    def _fail(self, reason: BudgetStop) -> NoReturn:
        if self._stop is None:
            self._stop = reason
        raise BudgetError(self._stop) from None

    def cancel(self) -> None:
        """Latch cancellation without refunding an in-flight reservation."""
        if self._stop is None:
            self._stop = BudgetStop.CANCELLED

    def _now(self) -> float:
        if self._stop is not None:
            raise BudgetError(self._stop)
        try:
            raw = self._clock()
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise ValueError("invalid clock")
            now = float(raw)
            if not math.isfinite(now) or (self._last_time is not None and now < self._last_time):
                raise ValueError("invalid clock")
        except Exception:
            self._fail(BudgetStop.CLOCK)
        self._last_time = now
        return now

    def check(self) -> float:
        """Check cancellation and absolute run/active-operation deadlines."""
        now = self._now()
        if now >= self._deadline or (
            self._operation_deadline is not None and now >= self._operation_deadline
        ):
            self._fail(BudgetStop.DEADLINE)
        return now

    def _idle(self) -> None:
        if self._active is not None:
            self._fail(BudgetStop.INVALID_SEQUENCE)

    def _size(self, value: int, limit: int, reason: BudgetStop) -> None:
        if not _integer(value, 0, limit):
            self._fail(reason)

    def check_context(self, size_bytes: int) -> None:
        self.check()
        self._size(size_bytes, self._limits.max_context_bytes, BudgetStop.CONTEXT_BYTES)

    def _begin(self, kind: str, now: float) -> float:
        deadline = min(self._deadline, now + self._limits.request_timeout)
        if deadline <= now:
            self._fail(BudgetStop.DEADLINE)
        self._active = kind
        self._operation_deadline = deadline
        return deadline

    def _finish(self, kind: str) -> None:
        self.check()
        if self._active != kind:
            self._fail(BudgetStop.INVALID_SEQUENCE)

    def _clear(self) -> None:
        self._active = None
        self._operation_deadline = None
        self._reservation = None

    def reserve_inference(
        self, *, context_bytes: int, input_token_bound: int | None, output_tokens: int
    ) -> float:
        """Reserve trusted input upper bound and requested output before generation."""
        now = self.check()
        self._idle()
        if self._pending_proposal:
            self._fail(BudgetStop.INVALID_SEQUENCE)
        self._size(context_bytes, self._limits.max_context_bytes, BudgetStop.CONTEXT_BYTES)
        if input_token_bound is None or not _integer(input_token_bound, 1, 1048576):
            self._fail(BudgetStop.TOKEN_BOUND)
        if not _integer(output_tokens, 1, self._limits.max_output_tokens):
            self._fail(BudgetStop.TOKENS)
        if self._turns >= self._limits.max_turns:
            self._fail(BudgetStop.TURNS)
        if (
            self._input + self._output + input_token_bound + output_tokens
            > self._limits.max_total_tokens
        ):
            self._fail(BudgetStop.TOKENS)
        self._turns += 1
        self._input += input_token_bound
        self._output += output_tokens
        self._reservation = (input_token_bound, output_tokens)
        return self._begin("inference", now)

    def finish_inference(self, usage: TokenUsage | None) -> None:
        """Validate reported usage; absent or lower usage never refunds reservations."""
        self._finish("inference")
        reservation = self._reservation
        if reservation is None:
            self._fail(BudgetStop.INVALID_SEQUENCE)
        if usage is not None:
            for count, bound in zip(
                (usage.input_tokens, usage.output_tokens), reservation, strict=True
            ):
                if count is not None and not _integer(count, 0, bound):
                    self._fail(BudgetStop.INVALID_USAGE)
        self._clear()

    def record_proposals(self, count: int) -> None:
        """Charge all observed proposals, including invalid or denied ones."""
        self.check()
        self._idle()
        if self._pending_proposal or not _integer(count, 1, 1048576):
            self._fail(BudgetStop.INVALID_SEQUENCE)
        self._proposals += count
        if self._proposals > self._limits.max_proposals:
            self._fail(BudgetStop.PROPOSALS)
        # M2 accepts one proposal per generation; batches cannot dispatch.
        self._pending_proposal = count == 1

    def check_dispatch(self) -> float:
        """Recheck before approval consumption, then reserve immediately before send."""
        now = self.check()
        self._idle()
        if self._dispatches >= self._limits.max_dispatches:
            self._fail(BudgetStop.DISPATCHES)
        if not self._pending_proposal:
            self._fail(BudgetStop.INVALID_SEQUENCE)
        if (
            self._last_dispatch is not None
            and now - self._last_dispatch < self._limits.min_dispatch_interval
        ):
            self._fail(BudgetStop.RATE)
        return now

    def reserve_dispatch(self) -> float:
        now = self.check_dispatch()
        self._pending_proposal = False
        self._dispatches += 1
        self._last_dispatch = now
        return self._begin("dispatch", now)

    def finish_dispatch(self, result_bytes: int) -> None:
        """Bound a normalized result; caller classifies possible external effects."""
        self._finish("dispatch")
        self._size(result_bytes, self._limits.max_result_bytes, BudgetStop.RESULT_BYTES)
        self._clear()

    def record_error(self) -> None:
        """Charge a failed operation or refusal; reservations remain charged."""
        self.check()
        was_dispatch = self._active == "dispatch"
        self._pending_proposal = False
        self._clear()
        self._errors += 1
        if was_dispatch:
            self._fail(BudgetStop.DISPATCH_FAILED)
        if self._errors >= self._limits.max_consecutive_errors:
            self._fail(BudgetStop.ERRORS)

    def record_success(self) -> None:
        """Reset consecutive errors only after a caller-classified successful action."""
        self.check()
        self._idle()
        if self._pending_proposal:
            self._fail(BudgetStop.INVALID_SEQUENCE)
        self._errors = 0
