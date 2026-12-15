"""Canonical, bounded fixed-array event encoding. No generic object serialization."""

import json
from datetime import datetime
from typing import cast

from taklebox.core.contracts import EvidenceLevel, ExecutionStatus, FailureKind, JsonValue, ToolRef
from taklebox.core.ledger import (
    MAX_EVENT_BYTES,
    ActionBinding,
    EventKind,
    EventReason,
    LedgerError,
    LedgerEvent,
    OutcomeEvidence,
    check_identity,
)
from taklebox.core.policy import ActionEffect
from taklebox.core.state import StateScope


def _array(value: JsonValue, length: int) -> list[JsonValue]:
    if not isinstance(value, list) or len(value) != length:
        raise LedgerError("invalid ledger record")
    return value


def _text(value: JsonValue) -> str:
    if not isinstance(value, str):
        raise LedgerError("invalid ledger record")
    check_identity(value)
    return value


def _int(value: JsonValue) -> int:
    if type(value) is not int:
        raise LedgerError("invalid ledger record")
    return value


def _optional_text(value: JsonValue) -> str | None:
    return None if value is None else _text(value)


def _optional_int(value: JsonValue) -> int | None:
    return None if value is None else _int(value)


def _binding_data(binding: ActionBinding | None) -> JsonValue:
    if binding is None:
        return None
    return [
        [binding.scope.agent_id, binding.scope.server_id, binding.scope.destination],
        binding.run_id,
        binding.actor_id,
        binding.action_id,
        binding.ref.server_id,
        binding.ref.name,
        binding.ref.schema_digest,
        binding.action_digest,
        binding.snapshot_digest,
        binding.policy_digest,
        binding.config_version,
        binding.policy_version,
        binding.integration_version,
        binding.state_version,
        binding.effect.value,
    ]


def _binding(value: JsonValue) -> ActionBinding | None:
    if value is None:
        return None
    v = _array(value, 15)
    agent, server, destination = _array(v[0], 3)
    return ActionBinding(
        StateScope(_text(agent), _text(server), _text(destination)),
        _text(v[1]),
        _text(v[2]),
        _text(v[3]),
        ToolRef(_text(v[4]), _text(v[5]), _text(v[6])),
        _text(v[7]),
        _text(v[8]),
        _text(v[9]),
        _text(v[10]),
        _text(v[11]),
        _text(v[12]),
        _int(v[13]),
        ActionEffect(_text(v[14])),
    )


def _outcome_data(outcome: OutcomeEvidence | None) -> JsonValue:
    if outcome is None:
        return None
    return [
        outcome.status.value,
        outcome.evidence.value,
        outcome.state_changed,
        None if outcome.cause is None else outcome.cause.value,
    ]


def _outcome(value: JsonValue) -> OutcomeEvidence | None:
    if value is None:
        return None
    status, evidence, changed, cause = _array(value, 4)
    if changed is not None and not isinstance(changed, bool):
        raise LedgerError("invalid ledger record")
    return OutcomeEvidence(
        ExecutionStatus(_text(status)),
        EvidenceLevel(_text(evidence)),
        changed,
        None if cause is None else FailureKind(_text(cause)),
    )


def encode_event(event: LedgerEvent) -> str:
    if not isinstance(event, LedgerEvent):
        raise LedgerError("invalid ledger record")
    data: list[JsonValue] = [
        event.version,
        [event.scope.agent_id, event.scope.server_id, event.scope.destination],
        event.run_id,
        event.sequence,
        event.observed_at.isoformat(),
        event.kind.value,
        event.attempt,
        event.correlation_id,
        _binding_data(event.binding),
        None if event.reason is None else event.reason.value,
        event.reviewer_id,
        _outcome_data(event.outcome),
        event.source_sequence,
        event.batch_count,
    ]
    text = json.dumps(data, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    if len(text) > MAX_EVENT_BYTES:
        raise LedgerError("ledger record exceeds byte limit")
    return text


def decode_event(text: str) -> LedgerEvent:
    """Reject unknown versions, noncanonical records, extra fields and malformed input."""
    try:
        if not isinstance(text, str) or len(text) > MAX_EVENT_BYTES or not text.isascii():
            raise LedgerError("invalid ledger record")
        v = _array(cast(JsonValue, json.loads(text)), 14)
        agent, server, destination = _array(v[1], 3)
        event = LedgerEvent(
            StateScope(_text(agent), _text(server), _text(destination)),
            _text(v[2]),
            _int(v[3]),
            datetime.fromisoformat(_text(v[4])),
            EventKind(_text(v[5])),
            _optional_int(v[6]),
            _optional_text(v[7]),
            _binding(v[8]),
            None if v[9] is None else EventReason(_text(v[9])),
            _optional_text(v[10]),
            _outcome(v[11]),
            _optional_int(v[12]),
            _optional_int(v[13]),
            _int(v[0]),
        )
        if encode_event(event) != text:
            raise LedgerError("noncanonical ledger record")
        return event
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise LedgerError("invalid ledger record") from None
