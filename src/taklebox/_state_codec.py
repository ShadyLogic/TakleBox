"""Explicit bounded SQLite record encoding; never serialize arbitrary runtime objects."""

import json
from datetime import datetime
from typing import cast

from taklebox.core.contracts import (
    EvidenceLevel,
    ExecutionOutcome,
    ExecutionStatus,
    FailureKind,
    JsonValue,
    OperationContext,
    ToolRef,
)
from taklebox.core.credentials import SecretRef, SecretScope
from taklebox.core.policy import ActionEffect, ActionScope
from taklebox.core.state import (
    ActionKey,
    DispatchIntent,
    Fact,
    ReconciliationRecord,
    RecordedFact,
    RecordedReference,
    StateDelta,
    StateError,
    StateScope,
    StateSnapshot,
    TerminalRecord,
)

MAX_RECORD_BYTES = 1048576


def _dump(value: JsonValue) -> str:
    text = json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    if len(text) > MAX_RECORD_BYTES:
        raise StateError("state record exceeds byte limit")
    return text


def _load(text: str) -> JsonValue:
    if not isinstance(text, str) or len(text) > MAX_RECORD_BYTES:
        raise StateError("invalid state record")
    return cast(JsonValue, json.loads(text))


def _array(value: JsonValue, size: int | None = None) -> list[JsonValue]:
    if not isinstance(value, list) or (size is not None and len(value) != size):
        raise StateError("invalid record structure")
    return value


def _text(value: JsonValue) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 1024:
        raise StateError("invalid record identity")
    return value


def _integer(value: JsonValue) -> int:
    if type(value) is not int:
        raise StateError("invalid record integer")
    return value


def _fact_value(value: JsonValue) -> bool | int:
    if isinstance(value, bool):
        return value
    return _integer(value)


def _scope_data(scope: StateScope) -> list[JsonValue]:
    return [scope.agent_id, scope.server_id, scope.destination]


def _scope(value: JsonValue) -> StateScope:
    agent, server, destination = _array(value, 3)
    return StateScope(_text(agent), _text(server), _text(destination))


def scope_key(scope: StateScope) -> str:
    return _dump(_scope_data(scope))


def _key_data(key: ActionKey) -> list[JsonValue]:
    return [key.run_id, key.action_id]


def _key(value: JsonValue) -> ActionKey:
    run, action = _array(value, 2)
    return ActionKey(_text(run), _text(action))


def _tool_data(ref: ToolRef) -> list[JsonValue]:
    return [ref.server_id, ref.name, ref.schema_digest]


def _tool(value: JsonValue) -> ToolRef:
    server, name, schema = _array(value, 3)
    return ToolRef(_text(server), _text(name), _text(schema))


def _reference_data(ref: SecretRef) -> list[JsonValue]:
    scope = ref.scope
    return [
        ref.reference_id,
        ref.generation,
        ref.version,
        scope.agent_id,
        _tool_data(scope.ref),
        scope.destination,
        scope.field_name,
    ]


def _reference(value: JsonValue) -> SecretRef:
    identity, generation, version, agent, tool, destination, name = _array(value, 7)
    scope = SecretScope(_text(agent), _tool(tool), _text(destination), _text(name))
    return SecretRef(_text(identity), scope, _integer(generation), _integer(version))


def _recorded_fact(value: JsonValue) -> RecordedFact:
    name, fact, source = _array(value, 3)
    return RecordedFact(Fact(_text(name), _fact_value(fact)), _key(source))


def _recorded_reference(value: JsonValue) -> RecordedReference:
    ref, source = _array(value, 2)
    return RecordedReference(_reference(ref), _key(source))


def encode_snapshot(snapshot: StateSnapshot) -> str:
    facts: list[JsonValue] = [
        [item.fact.name, item.fact.value, _key_data(item.source)] for item in snapshot.facts
    ]
    references: list[JsonValue] = [
        [_reference_data(item.reference), _key_data(item.source)] for item in snapshot.references
    ]
    return _dump(
        [
            _scope_data(snapshot.scope),
            snapshot.version,
            facts,
            references,
            snapshot.contract_version,
        ]
    )


def decode_snapshot(text: str) -> StateSnapshot:
    scope, version, facts, references, contract = _array(_load(text), 5)
    return StateSnapshot(
        _scope(scope),
        _integer(version),
        tuple(_recorded_fact(item) for item in _array(facts)),
        tuple(_recorded_reference(item) for item in _array(references)),
        _integer(contract),
    )


def _context_data(context: OperationContext) -> list[JsonValue]:
    return [context.run_id, context.correlation_id, context.deadline, context.version]


def _context(value: JsonValue) -> OperationContext:
    run, correlation, deadline, version = _array(value, 4)
    if isinstance(deadline, bool) or not isinstance(deadline, (float, int)):
        raise StateError("invalid operation deadline")
    return OperationContext(_text(run), _text(correlation), float(deadline), _integer(version))


def _action_scope_data(scope: ActionScope) -> list[JsonValue]:
    return [
        scope.actor_id,
        scope.agent_id,
        scope.run_id,
        scope.snapshot_digest,
        scope.config_version,
        scope.policy_version,
        scope.integration_version,
        scope.state_version,
    ]


def _action_scope(value: JsonValue) -> ActionScope:
    actor, agent, run, snapshot, config, policy, integration, state = _array(value, 8)
    return ActionScope(
        _text(actor),
        _text(agent),
        _text(run),
        _text(snapshot),
        _text(config),
        _text(policy),
        _text(integration),
        _text(state),
    )


def encode_intent(intent: DispatchIntent) -> str:
    return _dump(
        [
            _key_data(intent.key),
            _scope_data(intent.scope),
            _action_scope_data(intent.action_scope),
            _tool_data(intent.ref),
            intent.call_id,
            intent.action_digest,
            intent.expected_version,
            _context_data(intent.context),
            intent.effect.value,
            intent.created_at.isoformat(),
            intent.approver_id,
            intent.contract_version,
        ]
    )


def decode_intent(text: str) -> DispatchIntent:
    fields = _array(_load(text), 12)
    approver = fields[10]
    return DispatchIntent(
        _key(fields[0]),
        _scope(fields[1]),
        _action_scope(fields[2]),
        _tool(fields[3]),
        _text(fields[4]),
        _text(fields[5]),
        _integer(fields[6]),
        _context(fields[7]),
        ActionEffect(_text(fields[8])),
        datetime.fromisoformat(_text(fields[9])),
        None if approver is None else _text(approver),
        _integer(fields[11]),
    )


def encode_terminal(terminal: TerminalRecord) -> str:
    outcome = terminal.outcome
    return _dump(
        [
            _key_data(terminal.key),
            _context_data(outcome.context),
            outcome.status.value,
            outcome.evidence.value,
            outcome.state_changed,
            None if outcome.cause is None else outcome.cause.value,
            terminal.observed_at.isoformat(),
        ]
    )


def decode_terminal(text: str) -> TerminalRecord:
    key, context, status, evidence, changed, cause, observed = _array(_load(text), 7)
    if changed is not None and not isinstance(changed, bool):
        raise StateError("invalid terminal state change")
    outcome = ExecutionOutcome(
        _context(context),
        ExecutionStatus(_text(status)),
        EvidenceLevel(_text(evidence)),
        changed,
        None if cause is None else FailureKind(_text(cause)),
    )
    return TerminalRecord(_key(key), outcome, datetime.fromisoformat(_text(observed)))


def encode_delta(delta: StateDelta) -> str:
    facts: list[JsonValue] = [[fact.name, fact.value] for fact in delta.facts]
    references: list[JsonValue] = [_reference_data(ref) for ref in delta.references]
    return _dump([facts, references])


def _fact(value: JsonValue) -> Fact:
    name, fact = _array(value, 2)
    return Fact(_text(name), _fact_value(fact))


def decode_delta(text: str) -> StateDelta:
    facts, references = _array(_load(text), 2)
    return StateDelta(
        tuple(_fact(item) for item in _array(facts)),
        tuple(_reference(item) for item in _array(references)),
    )


def encode_reconciliation(record: ReconciliationRecord) -> str:
    return _dump(
        [
            _scope_data(record.scope),
            record.action_digest,
            record.expected_version,
            record.evidence_id,
            record.reviewer_id,
            record.reviewed_at.isoformat(),
            _load(encode_terminal(record.terminal)),
            _load(encode_delta(record.delta)),
        ]
    )


def decode_reconciliation(text: str) -> ReconciliationRecord:
    fields = _array(_load(text), 8)
    return ReconciliationRecord(
        _scope(fields[0]),
        _text(fields[1]),
        _integer(fields[2]),
        _text(fields[3]),
        _text(fields[4]),
        datetime.fromisoformat(_text(fields[5])),
        decode_terminal(_dump(fields[6])),
        decode_delta(_dump(fields[7])),
    )
