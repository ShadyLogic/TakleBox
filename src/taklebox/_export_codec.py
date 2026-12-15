"""Canonical checksummed offline envelope; no generic object or secret serialization."""

import hashlib
import json
from typing import cast

from taklebox._ledger_codec import decode_event, encode_event
from taklebox._state_codec import (
    decode_delta,
    decode_intent,
    decode_reconciliation,
    decode_snapshot,
    decode_terminal,
    encode_delta,
    encode_intent,
    encode_reconciliation,
    encode_snapshot,
    encode_terminal,
)
from taklebox.core.contracts import JsonValue
from taklebox.core.ledger import MAX_EVENT_COUNT, MAX_EXPORT_BYTES
from taklebox.core.run_evidence import (
    EXPORT_VERSION,
    ActionEvidence,
    RunEvidence,
    validate_evidence,
)
from taklebox.core.state import StateError


def _dump(value: JsonValue) -> str:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def _array(value: JsonValue, count: int | None = None) -> list[JsonValue]:
    if not isinstance(value, list) or (count is not None and len(value) != count):
        raise StateError("invalid export structure")
    return value


def _text(value: JsonValue) -> str:
    if not isinstance(value, str):
        raise StateError("invalid export field")
    return value


def _digest(payload: str) -> str:
    return hashlib.sha256(payload.encode("ascii")).hexdigest()


def _action_data(action: ActionEvidence) -> list[JsonValue]:
    # Existing state codec normalizes legacy integer monotonic deadlines to float.
    intent = encode_intent(decode_intent(encode_intent(action.intent)))
    terminal = action.terminal
    reconciliation = action.reconciliation
    terminal_data = (
        None if terminal is None else encode_terminal(decode_terminal(encode_terminal(terminal)))
    )
    review_data = (
        None
        if reconciliation is None
        else encode_reconciliation(decode_reconciliation(encode_reconciliation(reconciliation)))
    )
    return [
        intent,
        terminal_data,
        None if action.delta is None else encode_delta(action.delta),
        review_data,
    ]


def _action(value: JsonValue) -> ActionEvidence:
    intent, terminal, delta, reconciliation = _array(value, 4)
    return ActionEvidence(
        decode_intent(_text(intent)),
        None if terminal is None else decode_terminal(_text(terminal)),
        None if delta is None else decode_delta(_text(delta)),
        None if reconciliation is None else decode_reconciliation(_text(reconciliation)),
    )


def _encode(evidence: RunEvidence) -> str:
    validate_evidence(evidence)
    events: list[JsonValue] = []
    actions: list[JsonValue] = []
    baseline = encode_snapshot(evidence.baseline)
    size = len(baseline)
    for event in evidence.events:
        encoded = encode_event(event)
        size += len(encoded)
        if size > MAX_EXPORT_BYTES:
            raise StateError("export exceeds byte limit")
        events.append(encoded)
    for action in evidence.actions:
        record = _action_data(action)
        size += len(_dump(record))
        if size > MAX_EXPORT_BYTES:
            raise StateError("export exceeds byte limit")
        actions.append(record)
    payload = _dump([evidence.version, evidence.run_id, baseline, events, actions])
    if len(payload) > MAX_EXPORT_BYTES:
        raise StateError("export exceeds byte limit")
    envelope = _dump([EXPORT_VERSION, _digest(payload), payload])
    if len(envelope) > MAX_EXPORT_BYTES:
        raise StateError("export exceeds byte limit")
    return envelope


def encode_export(evidence: RunEvidence) -> str:
    """Encode one exact-scope run, with a corruption-detection digest."""
    try:
        return _encode(evidence)
    except Exception:
        raise StateError("invalid or oversized run export") from None


def decode_export(text: str) -> RunEvidence:
    """Strict canonical decoding and full evidence validation; never execute data."""
    try:
        if not isinstance(text, str) or len(text) > MAX_EXPORT_BYTES or not text.isascii():
            raise StateError("invalid export bytes")
        version, manifest, raw = _array(cast(JsonValue, json.loads(text)), 3)
        payload = _text(raw)
        if type(version) is not int or version != EXPORT_VERSION or manifest != _digest(payload):
            raise StateError("invalid export manifest")
        inner, run_id, baseline, events, actions = _array(cast(JsonValue, json.loads(payload)), 5)
        if type(inner) is not int or inner != EXPORT_VERSION:
            raise StateError("unsupported export version")
        event_rows = _array(events)
        action_rows = _array(actions)
        if not 1 <= len(event_rows) <= MAX_EVENT_COUNT or len(action_rows) > MAX_EVENT_COUNT:
            raise StateError("invalid export count")
        evidence = RunEvidence(
            _text(run_id),
            decode_snapshot(_text(baseline)),
            tuple(decode_event(_text(row)) for row in event_rows),
            tuple(_action(row) for row in action_rows),
            inner,
        )
        if _encode(evidence) != text:
            raise StateError("noncanonical export")
        return evidence
    except Exception:
        raise StateError("invalid or oversized run export") from None
