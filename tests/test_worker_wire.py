"""Private frame codec and composed synthetic worker boundary tests."""

import asyncio
from collections.abc import Callable

import pytest

from taklebox.core.contracts import JsonMapping
from taklebox.providers.worker_admission import AdmissionTicket
from taklebox.providers.worker_boundary import ClientResultGate, WorkerBoundary
from taklebox.providers.worker_wire import (
    MAX_FRAME_BYTES,
    FrameError,
    decode_frame,
    encode_frame,
    parse_ticket,
    read_frame,
    request_digest,
    ticket_fields,
)

RUNNER = "a" * 64
DEADLINE = 100


class Clock:
    now = 1

    def __call__(self) -> int:
        return self.now


def raw_frame(body: bytes) -> bytes:
    return len(body).to_bytes(4, "big") + body


def prepare_frame(text: str) -> bytes:
    return encode_frame({"kind": "prepare", "version": 1, "request": {"text": text}})


def consume_frame(ticket: AdmissionTicket) -> bytes:
    return encode_frame({"kind": "consume", "version": 1, "ticket": ticket_fields(ticket)})


class Fixture:
    def __init__(self) -> None:
        self.clock = Clock()
        self.renders = 0
        self.evaluations: list[tuple[int, ...]] = []
        self.late = False
        self.cancel_during_eval = False
        self.worker = WorkerBoundary(
            RUNNER, DEADLINE, 8, 2, self.render, self.evaluate, clock=self.clock
        )

    def render(self, request: JsonMapping) -> tuple[int, ...]:
        self.renders += 1
        text = request["text"]
        assert isinstance(text, str)
        return tuple(map(ord, text))

    def evaluate(
        self, tokens: tuple[int, ...], reserve: int, abort: Callable[[], bool]
    ) -> tuple[int, ...]:
        assert reserve == 2
        assert not abort()
        self.evaluations.append(tokens)
        if self.late:
            self.clock.now = DEADLINE
        if self.cancel_during_eval:
            self.worker.cancel()
        return (10, 11)

    def prepare(self, text: str) -> AdmissionTicket:
        response = decode_frame(self.worker.handle(prepare_frame(text)))
        assert response["kind"] == "prepared"
        return parse_ticket(response["ticket"])


def test_canonical_unicode_and_literal_brackets() -> None:
    message: JsonMapping = {"version": 1, "kind": "prepare", "request": {"text": 'é[{"x"}]'}}
    wire = encode_frame(message)
    assert decode_frame(wire) == message
    assert wire[4:] == '{"kind":"prepare","request":{"text":"é[{\\"x\\"}]"},"version":1}'.encode()


@pytest.mark.parametrize(
    "body",
    [
        b'{"kind":"cancel","version":1,"version":1}',
        b'{"kind":"cancel","version":true}',
        b'{"kind":"cancel","version":2}',
        b'{"kind":"cancel","extra":0,"version":1}',
        b'{"kind":"unknown","version":1}',
        b'{"version":1,"kind":"cancel"}',
        b'{"kind": "cancel","version":1}',
        b'{"kind":"prepare","request":{"x":NaN},"version":1}',
        b'{"kind":"prepare","request":{"x":9223372036854775808},"version":1}',
        b'{"kind":"prepare","request":{"x":"\\ud800"},"version":1}',
        b'{"kind":"prepare","request":{"x":"\xff"},"version":1}',
        b'{"kind":"prepare","request":' + b"[" * 30 + b"0" + b"]" * 30 + b',"version":1}',
    ],
)
def test_reject_invalid_wire_body(body: bytes) -> None:
    with pytest.raises(FrameError, match="invalid or incomplete"):
        decode_frame(raw_frame(body))


def test_reject_frame_lengths_and_trailing_data() -> None:
    valid = prepare_frame("x")
    for frame in (
        b"",
        b"\x00" * 4,
        (MAX_FRAME_BYTES + 1).to_bytes(4, "big"),
        valid[:-1],
        valid + b"x",
        valid + valid,
    ):
        with pytest.raises(FrameError):
            decode_frame(frame)


def test_reader_rejects_oversize_before_reading_body_and_partial_eof() -> None:
    async def check() -> None:
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader()
        reader.feed_data((MAX_FRAME_BYTES + 1).to_bytes(4, "big"))
        with pytest.raises(FrameError):
            await read_frame(reader, loop.time() + 1)
        reader = asyncio.StreamReader()
        reader.feed_data(prepare_frame("x")[:-1])
        reader.feed_eof()
        with pytest.raises(FrameError):
            await read_frame(reader, loop.time() + 1)
        reader = asyncio.StreamReader()
        reader.feed_data(prepare_frame("x"))
        assert (await read_frame(reader, loop.time() + 1))["kind"] == "prepare"
        reader.feed_data(prepare_frame("y"))
        with pytest.raises(FrameError):
            await read_frame(reader, loop.time())

    asyncio.run(check())


def test_exact_batch_and_independent_one_use_result_gate() -> None:
    fixture = Fixture()
    ticket = fixture.prepare("éabcde")
    assert ticket.input_tokens == 6
    assert ticket.request_digest == request_digest({"text": "éabcde"})
    assert fixture.evaluations == []
    response = fixture.worker.handle(consume_frame(ticket))
    assert fixture.evaluations == [tuple(map(ord, "éabcde"))]
    parent = ClientResultGate(ticket, clock=fixture.clock)
    assert parent.accept(response) == (10, 11)
    with pytest.raises(FrameError):
        parent.accept(response)
    with pytest.raises(FrameError):
        fixture.worker.handle(consume_frame(ticket))
    assert len(fixture.evaluations) == 1


def test_full_overflow_evidence_and_repack() -> None:
    fixture = Fixture()
    first = fixture.prepare("abc")
    overflow = decode_frame(fixture.worker.handle(prepare_frame("1234567")))
    assert overflow == {
        "kind": "overflow",
        "version": 1,
        "input_tokens": 7,
        "output_reserve": 2,
        "window": 8,
        "request_digest": request_digest({"text": "1234567"}),
    }
    replacement = fixture.prepare("xy")
    assert replacement.deadline_ns == first.deadline_ns == DEADLINE
    assert replacement.sequence > first.sequence
    assert fixture.evaluations == []
    fixture.worker.handle(consume_frame(replacement))
    assert fixture.evaluations == [(120, 121)]


def test_stale_or_wrong_direction_poison_worker() -> None:
    fixture = Fixture()
    old = fixture.prepare("x")
    new = fixture.prepare("y")
    with pytest.raises(FrameError):
        fixture.worker.handle(consume_frame(old))
    with pytest.raises(FrameError):
        fixture.worker.handle(consume_frame(new))
    assert fixture.evaluations == []

    fixture = Fixture()
    ticket = fixture.prepare("x")
    wrong = encode_frame({"kind": "prepared", "version": 1, "ticket": ticket_fields(ticket)})
    with pytest.raises(FrameError):
        fixture.worker.handle(wrong)
    with pytest.raises(FrameError):
        fixture.worker.handle(consume_frame(ticket))
    assert fixture.evaluations == []


@pytest.mark.parametrize("cancel", [False, True])
def test_expired_or_cancelled_before_consume_never_evaluates(cancel: bool) -> None:
    fixture = Fixture()
    ticket = fixture.prepare("x")
    if cancel:
        fixture.worker.cancel()
    else:
        fixture.clock.now = DEADLINE
    with pytest.raises(FrameError):
        fixture.worker.handle(consume_frame(ticket))
    assert fixture.evaluations == []


@pytest.mark.parametrize("cancel", [False, True])
def test_post_admission_expiry_or_cancel_never_emits_result(cancel: bool) -> None:
    fixture = Fixture()
    ticket = fixture.prepare("x")
    fixture.late = not cancel
    fixture.cancel_during_eval = cancel
    with pytest.raises(FrameError):
        fixture.worker.handle(consume_frame(ticket))
    assert fixture.evaluations == [(120,)]
    with pytest.raises(FrameError):
        fixture.worker.handle(consume_frame(ticket))


@pytest.mark.parametrize("cancel", [False, True])
def test_parent_rejects_late_or_cancelled_in_transit(cancel: bool) -> None:
    fixture = Fixture()
    ticket = fixture.prepare("x")
    response = fixture.worker.handle(consume_frame(ticket))
    parent = ClientResultGate(ticket, clock=fixture.clock)
    if cancel:
        parent.cancel()
    else:
        fixture.clock.now = DEADLINE
    with pytest.raises(FrameError):
        parent.accept(response)
    assert len(fixture.evaluations) == 1


def test_cancel_frame_and_malformed_frame_fail_closed() -> None:
    fixture = Fixture()
    ticket = fixture.prepare("x")
    response = fixture.worker.handle(encode_frame({"kind": "cancel", "version": 1}))
    assert decode_frame(response) == {"kind": "cancelled", "version": 1}
    with pytest.raises(FrameError):
        fixture.worker.handle(consume_frame(ticket))
    assert fixture.evaluations == []

    fixture = Fixture()
    ticket = fixture.prepare("x")
    with pytest.raises(FrameError):
        fixture.worker.handle(b"bad")
    with pytest.raises(FrameError):
        fixture.worker.handle(consume_frame(ticket))
    assert fixture.evaluations == []


def test_out_of_band_cancel_prevents_further_render() -> None:
    fixture = Fixture()
    fixture.worker.cancel()
    with pytest.raises(FrameError):
        fixture.worker.handle(prepare_frame("x"))
    assert fixture.renders == 0
    assert fixture.evaluations == []


def test_callback_cancellation_poisoning_preserves_cancellation() -> None:
    clock = Clock()

    def render(request: JsonMapping) -> tuple[int, ...]:
        raise asyncio.CancelledError

    def evaluate(
        tokens: tuple[int, ...], reserve: int, abort: Callable[[], bool]
    ) -> tuple[int, ...]:
        pytest.fail("refused preparation evaluated")

    worker = WorkerBoundary(RUNNER, DEADLINE, 8, 2, render, evaluate, clock=clock)
    with pytest.raises(asyncio.CancelledError):
        worker.handle(prepare_frame("x"))
    with pytest.raises(FrameError):
        worker.handle(prepare_frame("x"))
