"""Offline framed worker/client control boundary, with trusted fixture callbacks."""

import time
from collections.abc import Callable
from threading import Event, Lock
from typing import cast

from taklebox.core.contracts import JsonMapping, JsonValue
from taklebox.providers.worker_admission import (
    AdmissionError,
    AdmissionGate,
    AdmissionStop,
    AdmissionTicket,
)
from taklebox.providers.worker_wire import (
    VERSION,
    FrameError,
    decode_frame,
    encode_frame,
    parse_ticket,
    request_digest,
    result_tokens,
    ticket_fields,
)


class WorkerBoundary:
    """One turn, one serial handler; callbacks are trusted, not sandboxed.

    Renderer must not evaluate. Evaluator receives only admitted frozen tokens,
    a full reserve and a cooperative abort predicate. No provider/CLI uses this
    boundary yet. Cancellation during an active handler is out-of-band.
    """

    def __init__(
        self,
        runner_digest: str,
        deadline_ns: int,
        window: int,
        output_reserve: int,
        render: Callable[[JsonMapping], tuple[int, ...]],
        evaluate: Callable[[tuple[int, ...], int, Callable[[], bool]], tuple[int, ...]],
        *,
        clock: Callable[[], int] = time.monotonic_ns,
    ) -> None:
        self._gate = AdmissionGate(runner_digest, deadline_ns, window, output_reserve, clock=clock)
        self._deadline = deadline_ns
        self._window = window
        self._reserve = output_reserve
        self._render = render
        self._evaluate = evaluate
        self._clock = clock
        self._serial = Lock()
        self._cancelled = Event()
        self._terminal = False

    def cancel(self) -> None:
        self._cancelled.set()
        self._gate.cancel()

    def handle(self, frame: bytes) -> bytes:
        if not self._serial.acquire(blocking=False):
            self.cancel()
            raise FrameError()
        try:
            if self._terminal or self._cancelled.is_set() or self._clock() >= self._deadline:
                raise FrameError()
            message = decode_frame(frame)
            kind = message["kind"]
            if kind == "cancel":
                self.cancel()
                self._terminal = True
                return encode_frame({"version": VERSION, "kind": "cancelled"})
            if kind == "prepare":
                return self._prepare(cast(JsonMapping, message["request"]))
            if kind != "consume":
                raise FrameError()
            ticket = parse_ticket(message["ticket"])
            batch = self._gate.admit(ticket)
            self._terminal = True
            if self._gate.abort_requested():
                raise FrameError()
            output = self._evaluate(batch.tokens, self._reserve, self._gate.abort_requested)
            if type(output) is not tuple or len(output) > self._reserve:
                raise FrameError()
            wire_tokens: list[JsonValue] = list(output)
            result_tokens(wire_tokens, self._reserve)
            response = encode_frame(
                {
                    "version": VERSION,
                    "kind": "result",
                    "ticket": ticket_fields(ticket),
                    "tokens": wire_tokens,
                }
            )
            self._gate.finish(ticket, len(output))
            return response
        except Exception:
            self._terminal = True
            self.cancel()
            raise FrameError() from None
        except BaseException:
            self._terminal = True
            self.cancel()
            raise
        finally:
            self._serial.release()

    def _prepare(self, request: JsonMapping) -> bytes:
        digest = request_digest(request)
        tokens = self._render(request)
        try:
            ticket = self._gate.prepare(digest, tokens)
        except AdmissionError as error:
            if error.reason != AdmissionStop.WINDOW:
                raise
            return encode_frame(
                {
                    "version": VERSION,
                    "kind": "overflow",
                    "input_tokens": len(tokens),
                    "output_reserve": self._reserve,
                    "window": self._window,
                    "request_digest": digest,
                }
            )
        return encode_frame(
            {"version": VERSION, "kind": "prepared", "ticket": ticket_fields(ticket)}
        )


class ClientResultGate:
    """Independent, single-use result refusal after the trusted consume send."""

    def __init__(
        self, ticket: AdmissionTicket, *, clock: Callable[[], int] = time.monotonic_ns
    ) -> None:
        self._ticket = ticket
        self._clock = clock
        self._lock = Lock()
        self._closed = False

    def cancel(self) -> None:
        with self._lock:
            self._closed = True

    def accept(self, frame: bytes) -> tuple[int, ...]:
        with self._lock:
            if self._closed:
                raise FrameError()
            self._closed = True
            if self._clock() >= self._ticket.deadline_ns:
                raise FrameError()
            message = decode_frame(frame)
            if message["kind"] != "result" or parse_ticket(message["ticket"]) != self._ticket:
                raise FrameError()
            tokens = result_tokens(message["tokens"], self._ticket.output_reserve)
            if self._clock() >= self._ticket.deadline_ns:
                raise FrameError()
            return tokens
