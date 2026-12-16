"""Bounded private worker wire frames; no process launch or provider registration."""

import asyncio
import hashlib
import json
import math
from typing import cast

from taklebox.core.contracts import JsonMapping, JsonValue
from taklebox.providers.worker_admission import (
    MAX_INPUT_TOKENS,
    MAX_RESERVE,
    MAX_WINDOW,
    AdmissionTicket,
)

MAX_FRAME_BYTES = 262144
MAX_DEPTH = 24
VERSION = 1
_FIELDS = {
    "prepare": {"request"},
    "prepared": {"ticket"},
    "overflow": {"input_tokens", "output_reserve", "window", "request_digest"},
    "consume": {"ticket"},
    "result": {"ticket", "tokens"},
    "cancel": set(),
    "cancelled": set(),
}


class FrameError(ValueError):
    """Never include raw frame data or an underlying parser exception."""

    def __init__(self) -> None:
        super().__init__("invalid or incomplete worker frame")


def _object(value: JsonValue) -> JsonMapping:
    if not isinstance(value, dict):
        raise FrameError()
    return value


def _integer(value: JsonValue) -> int:
    if type(value) is not int:
        raise FrameError()
    return value


def _string(value: JsonValue) -> str:
    if not isinstance(value, str):
        raise FrameError()
    return value


def _unique(pairs: list[tuple[str, JsonValue]]) -> JsonMapping:
    result: JsonMapping = {}
    for key, value in pairs:
        if key in result:
            raise FrameError()
        result[key] = value
    return result


def _depth(raw: bytes) -> None:
    depth = 0
    quoted = False
    escaped = False
    for byte in raw:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 123):
            depth += 1
            if depth > MAX_DEPTH:
                raise FrameError()
        elif byte in (93, 125):
            depth -= 1
            if depth < 0:
                raise FrameError()


def _tree(value: JsonValue, depth: int = 0) -> None:
    if depth > MAX_DEPTH:
        raise FrameError()
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise FrameError()
            _tree(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            _tree(child, depth + 1)
    elif type(value) is int and not -(2**63) <= value < 2**63:
        raise FrameError()
    elif isinstance(value, float) and not math.isfinite(value):
        raise FrameError()


def canonical_body(value: JsonMapping) -> bytes:
    """Version-1 Python canonical JSON, not an RFC 8785 implementation."""
    try:
        _tree(value)
        raw = json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode("utf-8")
        if not 1 <= len(raw) <= MAX_FRAME_BYTES:
            raise FrameError()
        _depth(raw)
        return raw
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        raise FrameError() from None


def request_digest(request: JsonMapping) -> str:
    return hashlib.sha256(canonical_body(request)).hexdigest()


def ticket_fields(ticket: AdmissionTicket) -> JsonMapping:
    return {
        "runner_digest": ticket.runner_digest,
        "request_digest": ticket.request_digest,
        "token_digest": ticket.token_digest,
        "sequence": ticket.sequence,
        "deadline_ns": ticket.deadline_ns,
        "input_tokens": ticket.input_tokens,
        "output_reserve": ticket.output_reserve,
        "window": ticket.window,
    }


def parse_ticket(value: JsonValue) -> AdmissionTicket:
    fields = _object(value)
    try:
        ticket = AdmissionTicket(
            _string(fields["runner_digest"]),
            _string(fields["request_digest"]),
            _string(fields["token_digest"]),
            _integer(fields["sequence"]),
            _integer(fields["deadline_ns"]),
            _integer(fields["input_tokens"]),
            _integer(fields["output_reserve"]),
            _integer(fields["window"]),
        )
        if fields != ticket_fields(ticket):
            raise FrameError()
        return ticket
    except (KeyError, ValueError):
        raise FrameError() from None


def result_tokens(value: JsonValue, reserve: int) -> tuple[int, ...]:
    if not isinstance(value, list) or len(value) > reserve:
        raise FrameError()
    result = tuple(_integer(token) for token in value)
    if any(not 0 <= token < 2**31 for token in result):
        raise FrameError()
    return result


def _validate(message: JsonMapping) -> None:
    kind = message.get("kind")
    version = message.get("version")
    if (
        type(version) is not int
        or version != VERSION
        or not isinstance(kind, str)
        or kind not in _FIELDS
        or set(message) != {"kind", "version"} | _FIELDS[kind]
    ):
        raise FrameError()
    if kind == "prepare":
        _object(message["request"])
    elif kind in ("prepared", "consume", "result"):
        ticket = parse_ticket(message["ticket"])
        if kind == "result":
            result_tokens(message["tokens"], ticket.output_reserve)
    elif kind == "overflow":
        count = _integer(message["input_tokens"])
        reserve = _integer(message["output_reserve"])
        window = _integer(message["window"])
        digest = _string(message["request_digest"])
        if (
            not 1 <= count <= MAX_INPUT_TOKENS
            or not 1 <= reserve <= MAX_RESERVE
            or not reserve < window <= MAX_WINDOW
            or count + reserve <= window
            or len(digest) != 64
            or any(char not in "0123456789abcdef" for char in digest)
        ):
            raise FrameError()


def encode_frame(message: JsonMapping) -> bytes:
    _validate(message)
    raw = canonical_body(message)
    return len(raw).to_bytes(4, "big") + raw


def frame_body_size(header: bytes) -> int:
    if len(header) != 4:
        raise FrameError()
    size = int.from_bytes(header, "big")
    if not 1 <= size <= MAX_FRAME_BYTES:
        raise FrameError()
    return size


def decode_frame(frame: bytes) -> JsonMapping:
    size = frame_body_size(frame[:4])
    if len(frame) != size + 4:
        raise FrameError()
    raw = frame[4:]
    try:
        _depth(raw)
        value = cast(JsonValue, json.loads(raw.decode("utf-8"), object_pairs_hook=_unique))
        message = _object(value)
        if canonical_body(message) != raw:
            raise FrameError()
        _validate(message)
        return message
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        raise FrameError() from None


async def read_frame(reader: asyncio.StreamReader, deadline: float) -> JsonMapping:
    """One bounded frame, same absolute caller deadline; close stream on failure."""
    loop = asyncio.get_running_loop()
    if not math.isfinite(deadline) or loop.time() >= deadline:
        raise FrameError()
    try:
        async with asyncio.timeout_at(deadline):
            header = await reader.readexactly(4)
            size = frame_body_size(header)
            payload = await reader.readexactly(size)
            result = decode_frame(header + payload)
        if loop.time() >= deadline:
            raise FrameError()
        return result
    except (asyncio.IncompleteReadError, TimeoutError):
        raise FrameError() from None
