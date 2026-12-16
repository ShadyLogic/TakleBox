"""Worker admission boundary tests; no real native computation or IPC."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest

from taklebox.providers.worker_admission import (
    AdmissionError,
    AdmissionGate,
    AdmissionStop,
    AdmissionTicket,
)

RUNNER = "a" * 64
REQUEST = "b" * 64
DEADLINE = 100


class Clock:
    now = 1

    def __call__(self) -> int:
        return self.now


def gate(clock: Clock) -> AdmissionGate:
    return AdmissionGate(RUNNER, DEADLINE, 8, 2, clock=clock)


def test_exact_fit_and_single_use_frozen_batch() -> None:
    clock = Clock()
    worker = gate(clock)
    tokens = (1, 2, 3, 4, 5, 6)
    ticket = worker.prepare(REQUEST, tokens)
    assert ticket.input_tokens + ticket.output_reserve == ticket.window
    admitted = worker.admit(ticket)
    assert admitted.tokens is tokens
    assert admitted.ticket == ticket
    with pytest.raises(AdmissionError, match="state"):
        worker.admit(ticket)
    worker.finish(ticket, 2)
    with pytest.raises(AdmissionError, match="state"):
        worker.finish(ticket, 2)
    with pytest.raises(AdmissionError, match="state"):
        worker.prepare(REQUEST, tokens)


def test_overflow_invalidates_previous_ticket_and_preserves_deadline() -> None:
    clock = Clock()
    worker = gate(clock)
    old = worker.prepare(REQUEST, (1,))
    with pytest.raises(AdmissionError, match="window"):
        worker.prepare(REQUEST, (1,) * 7)
    with pytest.raises(AdmissionError, match="state"):
        worker.admit(old)
    clock.now = 99
    new = worker.prepare("c" * 64, (1,) * 6)
    assert new.sequence > old.sequence
    assert new.deadline_ns == old.deadline_ns == DEADLINE
    clock.now = DEADLINE
    with pytest.raises(AdmissionError, match="deadline"):
        worker.admit(new)


@pytest.mark.parametrize(
    "change",
    ["runner", "request", "tokens", "deadline", "sequence", "reserve", "window", "count"],
)
def test_mismatched_ticket_stops_without_batch(change: str) -> None:
    worker = gate(Clock())
    ticket = worker.prepare(REQUEST, (1, 2))
    mismatches = {
        "runner": replace(ticket, runner_digest="c" * 64),
        "request": replace(ticket, request_digest="c" * 64),
        "tokens": replace(ticket, token_digest="c" * 64),
        "deadline": replace(ticket, deadline_ns=DEADLINE + 1),
        "sequence": replace(ticket, sequence=2),
        "reserve": replace(ticket, output_reserve=3),
        "window": replace(ticket, window=9),
        "count": replace(ticket, input_tokens=3),
    }
    with pytest.raises(AdmissionError, match="mismatch"):
        worker.admit(mismatches[change])
    with pytest.raises(AdmissionError, match="state"):
        worker.admit(ticket)


def test_replaced_ticket_cannot_admit_even_with_same_request() -> None:
    worker = gate(Clock())
    old = worker.prepare(REQUEST, (1,))
    new = worker.prepare(REQUEST, (1,))
    assert old.token_digest == new.token_digest
    assert old.sequence != new.sequence
    with pytest.raises(AdmissionError, match="mismatch"):
        worker.admit(old)
    with pytest.raises(AdmissionError, match="state"):
        worker.admit(new)


def test_two_competing_consumers_only_one_gets_batch() -> None:
    worker = gate(Clock())
    ticket = worker.prepare(REQUEST, (1,))
    barrier = Barrier(2)

    def consume() -> bool:
        barrier.wait(timeout=5)
        try:
            worker.admit(ticket)
        except AdmissionError as error:
            assert error.reason == AdmissionStop.STATE
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(consume)
        second = pool.submit(consume)
        assert sorted((first.result(timeout=5), second.result(timeout=5))) == [False, True]


def test_queued_expiry_and_cancel_before_admission() -> None:
    clock = Clock()
    worker = gate(clock)
    ticket = worker.prepare(REQUEST, (1,))
    clock.now = DEADLINE
    with pytest.raises(AdmissionError, match="deadline"):
        worker.admit(ticket)
    assert worker.abort_requested()

    worker = gate(Clock())
    ticket = worker.prepare(REQUEST, (1,))
    worker.cancel()
    with pytest.raises(AdmissionError, match="state"):
        worker.admit(ticket)
    assert worker.abort_requested()


def test_valid_admission_then_delayed_native_entry_cannot_publish() -> None:
    clock = Clock()
    worker = gate(clock)
    ticket = worker.prepare(REQUEST, (1,))
    clock.now = DEADLINE - 1
    admitted = worker.admit(ticket)
    assert not worker.abort_requested()
    # Simulate descheduling after the last pre-native check. Admission was
    # valid; physical computation can be late under ADR 0010.
    clock.now = DEADLINE
    fake_native_entries = [admitted.tokens]
    assert fake_native_entries == [(1,)]
    published: list[AdmissionTicket] = []
    with pytest.raises(AdmissionError, match="deadline"):
        worker.finish(ticket, 1)
        published.append(ticket)
    assert not published
    assert worker.abort_requested()
    with pytest.raises(AdmissionError, match="state"):
        worker.prepare(REQUEST, (1,))


def test_abort_after_admission_or_cancellation_is_sticky() -> None:
    clock = Clock()
    worker = gate(clock)
    ticket = worker.prepare(REQUEST, (1,))
    worker.admit(ticket)
    clock.now = DEADLINE
    assert worker.abort_requested()
    with pytest.raises(AdmissionError, match="state"):
        worker.finish(ticket, 1)

    worker = gate(Clock())
    ticket = worker.prepare(REQUEST, (1,))
    worker.admit(ticket)
    worker.cancel()
    assert worker.abort_requested()
    with pytest.raises(AdmissionError, match="state"):
        worker.finish(ticket, 1)


@pytest.mark.parametrize("count", [-1, 3, True])
def test_invalid_native_output_count_never_reopens_gate(count: int) -> None:
    worker = gate(Clock())
    ticket = worker.prepare(REQUEST, (1,))
    worker.admit(ticket)
    with pytest.raises(AdmissionError, match="invalid"):
        worker.finish(ticket, count)
    with pytest.raises(AdmissionError, match="state"):
        worker.admit(ticket)


@pytest.mark.parametrize("tokens", [(), (True,), (-1,), (2**31,)])
def test_invalid_native_input_invalidates_preparation(tokens: tuple[int, ...]) -> None:
    worker = gate(Clock())
    ticket = worker.prepare(REQUEST, (1,))
    with pytest.raises(AdmissionError, match="invalid"):
        worker.prepare(REQUEST, tokens)
    with pytest.raises(AdmissionError, match="state"):
        worker.admit(ticket)


def test_cross_worker_incarnation_receipt_is_refused() -> None:
    clock = Clock()
    first = gate(clock)
    old = first.prepare(REQUEST, (1,))
    second = AdmissionGate("c" * 64, DEADLINE, 8, 2, clock=clock)
    second.prepare(REQUEST, (1,))
    with pytest.raises(AdmissionError, match="mismatch"):
        second.admit(old)
