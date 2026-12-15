"""Verified state and sanitized intent contracts; no storage or dispatch."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from taklebox.core.approval import ApprovalRecord, OperatorDecision
from taklebox.core.contracts import (
    EvidenceLevel,
    ExecutionOutcome,
    ExecutionStatus,
    OperationContext,
    ToolRef,
)
from taklebox.core.credentials import SecretRef, SecretScope
from taklebox.core.policy import ActionEffect, ActionScope, EffectiveAction

STATE_CONTRACT_VERSION = 1
MAX_STATE_VERSION = 2**63 - 1
MAX_STATE_FIELDS = 256


class StateError(ValueError):
    """Fixed state or intent diagnostic."""


def _identity(value: str) -> None:
    if not isinstance(value, str) or not value.strip() or len(value) > 1024:
        raise StateError("invalid state identity")


def _version(value: int) -> None:
    if type(value) is not int or not 0 <= value <= MAX_STATE_VERSION:
        raise StateError("invalid state version")


def _utc(value: datetime) -> None:
    if not isinstance(value, datetime) or value.tzinfo != UTC:
        raise StateError("UTC timestamp required")


@dataclass(frozen=True, slots=True)
class StateScope:
    """Independent verified state per agent, server and configured destination."""

    agent_id: str
    server_id: str
    destination: str = field(repr=False)

    def __post_init__(self) -> None:
        for value in (self.agent_id, self.server_id, self.destination):
            _identity(value)

    def contains(self, scope: SecretScope) -> bool:
        return (
            scope.agent_id == self.agent_id
            and scope.ref.server_id == self.server_id
            and scope.destination == self.destination
        )


@dataclass(frozen=True, slots=True)
class ActionKey:
    run_id: str
    action_id: str

    def __post_init__(self) -> None:
        _identity(self.run_id)
        _identity(self.action_id)


@dataclass(frozen=True, slots=True)
class Fact:
    """Trusted named boolean or bounded integer; no arbitrary result strings."""

    name: str
    value: bool | int

    def __post_init__(self) -> None:
        _identity(self.name)
        if type(self.value) is not bool and (
            type(self.value) is not int or not -MAX_STATE_VERSION <= self.value <= MAX_STATE_VERSION
        ):
            raise StateError("invalid verified fact")


@dataclass(frozen=True, slots=True)
class RecordedFact:
    fact: Fact
    source: ActionKey

    def __post_init__(self) -> None:
        if not isinstance(self.fact, Fact) or not isinstance(self.source, ActionKey):
            raise StateError("invalid fact provenance")


@dataclass(frozen=True, slots=True)
class RecordedReference:
    reference: SecretRef = field(repr=False)
    source: ActionKey

    def __post_init__(self) -> None:
        if not isinstance(self.reference, SecretRef) or not isinstance(self.source, ActionKey):
            raise StateError("invalid reference provenance")


@dataclass(frozen=True, slots=True)
class StateSnapshot:
    scope: StateScope
    version: int = 0
    facts: tuple[RecordedFact, ...] = ()
    references: tuple[RecordedReference, ...] = field(default=(), repr=False)
    contract_version: int = STATE_CONTRACT_VERSION

    def __post_init__(self) -> None:
        _version(self.version)
        if (
            not isinstance(self.scope, StateScope)
            or type(self.contract_version) is not int
            or self.contract_version != STATE_CONTRACT_VERSION
            or not isinstance(self.facts, tuple)
            or not isinstance(self.references, tuple)
            or len(self.facts) + len(self.references) > MAX_STATE_FIELDS
            or any(not isinstance(item, RecordedFact) for item in self.facts)
            or any(not isinstance(item, RecordedReference) for item in self.references)
        ):
            raise StateError("invalid state snapshot")
        if len({item.fact.name for item in self.facts}) != len(self.facts) or len(
            {item.reference.scope for item in self.references}
        ) != len(self.references):
            raise StateError("duplicate state field")
        if any(not self.scope.contains(item.reference.scope) for item in self.references):
            raise StateError("reference outside state scope")

    def contains_references(self, references: tuple[SecretRef, ...]) -> bool:
        committed = {item.reference for item in self.references}
        return all(reference in committed for reference in references)


@dataclass(frozen=True, slots=True)
class StateDelta:
    """Trusted reducer output, applied only with verified application evidence."""

    facts: tuple[Fact, ...] = ()
    references: tuple[SecretRef, ...] = field(default=(), repr=False)

    def __post_init__(self) -> None:
        if (
            not isinstance(self.facts, tuple)
            or not isinstance(self.references, tuple)
            or len(self.facts) + len(self.references) > MAX_STATE_FIELDS
            or any(not isinstance(item, Fact) for item in self.facts)
            or any(not isinstance(item, SecretRef) for item in self.references)
        ):
            raise StateError("invalid state delta")
        if len({item.name for item in self.facts}) != len(self.facts) or len(
            {item.scope for item in self.references}
        ) != len(self.references):
            raise StateError("duplicate delta field")

    @property
    def empty(self) -> bool:
        return not self.facts and not self.references


@dataclass(frozen=True, slots=True)
class DispatchIntent:
    """Sanitized exact action metadata, never injected arguments or secret values."""

    key: ActionKey
    scope: StateScope
    action_scope: ActionScope
    ref: ToolRef
    call_id: str
    action_digest: str
    expected_version: int
    context: OperationContext
    effect: ActionEffect
    created_at: datetime
    approver_id: str | None = None
    contract_version: int = STATE_CONTRACT_VERSION

    def __post_init__(self) -> None:
        _version(self.expected_version)
        _identity(self.call_id)
        _utc(self.created_at)
        if (
            not isinstance(self.key, ActionKey)
            or not isinstance(self.scope, StateScope)
            or not isinstance(self.action_scope, ActionScope)
            or not isinstance(self.ref, ToolRef)
            or not isinstance(self.context, OperationContext)
            or not isinstance(self.effect, ActionEffect)
            or self.effect == ActionEffect.DESTRUCTIVE
            or type(self.contract_version) is not int
            or self.contract_version != STATE_CONTRACT_VERSION
            or self.key.run_id != self.context.run_id
            or self.key.run_id != self.action_scope.run_id
            or self.scope.agent_id != self.action_scope.agent_id
            or self.scope.server_id != self.ref.server_id
            or self.action_scope.state_version != str(self.expected_version)
        ):
            raise StateError("invalid dispatch intent")
        if (
            not isinstance(self.action_digest, str)
            or len(self.action_digest) != 64
            or any(char not in "0123456789abcdef" for char in self.action_digest)
        ):
            raise StateError("invalid action digest")
        if self.approver_id is not None:
            _identity(self.approver_id)
        elif self.effect != ActionEffect.READ_ONLY:
            raise StateError("approval evidence required")

    @classmethod
    def from_action(
        cls,
        action: EffectiveAction,
        snapshot: StateSnapshot,
        context: OperationContext,
        created_at: datetime,
        *,
        approval: ApprovalRecord | None = None,
    ) -> "DispatchIntent":
        """Build evidence after policy/approval; does not independently authorize."""
        if (
            snapshot.scope
            != StateScope(action.scope.agent_id, action.ref.server_id, action.destination)
            or action.scope.state_version != str(snapshot.version)
            or not snapshot.contains_references(action.secret_references)
        ):
            raise StateError("stale or uncommitted action state")
        digest = action.digest()
        if approval is not None:
            if (
                not isinstance(approval, ApprovalRecord)
                or approval.decision != OperatorDecision.APPROVE
                or approval.run_id != action.scope.run_id
                or approval.action_id != action.action_id
                or approval.call_id != action.call_id
                or approval.action_digest != digest
            ):
                raise StateError("approval evidence mismatch")
        elif action.secret_references:
            raise StateError("credential approval evidence required")
        return cls(
            ActionKey(action.scope.run_id, action.action_id),
            snapshot.scope,
            action.scope,
            action.ref,
            action.call_id,
            digest,
            snapshot.version,
            context,
            action.effect,
            created_at,
            approval.approver_id if approval is not None else None,
        )


@dataclass(frozen=True, slots=True)
class TerminalRecord:
    key: ActionKey
    outcome: ExecutionOutcome
    observed_at: datetime

    def __post_init__(self) -> None:
        _utc(self.observed_at)
        if (
            not isinstance(self.key, ActionKey)
            or not isinstance(self.outcome, ExecutionOutcome)
            or self.key.run_id != self.outcome.context.run_id
        ):
            raise StateError("invalid terminal record")


def apply_terminal(
    snapshot: StateSnapshot,
    intent: DispatchIntent,
    terminal: TerminalRecord,
    delta: StateDelta,
) -> StateSnapshot:
    """Pure optimistic transition; adapter must commit terminal and snapshot atomically."""
    if (
        snapshot.scope != intent.scope
        or snapshot.version != intent.expected_version
        or terminal.key != intent.key
        or terminal.outcome.context != intent.context
        or terminal.observed_at < intent.created_at
    ):
        raise StateError("stale or mismatched terminal transition")
    outcome = terminal.outcome
    changed = (
        outcome.status == ExecutionStatus.SUCCESS
        and outcome.evidence == EvidenceLevel.APPLICATION
        and outcome.state_changed is True
    )
    if changed != (not delta.empty) or (not changed and outcome.state_changed is True):
        raise StateError("verified change and delta must agree")
    if delta.empty:
        return snapshot
    if snapshot.version >= MAX_STATE_VERSION:
        raise StateError("state version exhausted")
    if any(not snapshot.scope.contains(reference.scope) for reference in delta.references):
        raise StateError("delta reference outside state scope")
    facts = {item.fact.name: item for item in snapshot.facts}
    references = {item.reference.scope: item for item in snapshot.references}
    for fact in delta.facts:
        facts[fact.name] = RecordedFact(fact, intent.key)
    for reference in delta.references:
        references[reference.scope] = RecordedReference(reference, intent.key)
    return StateSnapshot(
        snapshot.scope,
        snapshot.version + 1,
        tuple(facts.values()),
        tuple(references.values()),
    )


@dataclass(frozen=True, slots=True)
class ReconciliationRecord:
    """Trusted reviewed application evidence; no transport or new credential authority."""

    scope: StateScope
    action_digest: str
    expected_version: int
    evidence_id: str
    reviewer_id: str
    reviewed_at: datetime
    terminal: TerminalRecord
    delta: StateDelta = field(default_factory=StateDelta)

    def __post_init__(self) -> None:
        _version(self.expected_version)
        _utc(self.reviewed_at)
        _identity(self.evidence_id)
        _identity(self.reviewer_id)
        if (
            not isinstance(self.scope, StateScope)
            or not isinstance(self.action_digest, str)
            or len(self.action_digest) != 64
            or any(char not in "0123456789abcdef" for char in self.action_digest)
            or not isinstance(self.terminal, TerminalRecord)
            or not isinstance(self.delta, StateDelta)
            or self.delta.references
        ):
            raise StateError("invalid reconciliation record")
        outcome = self.terminal.outcome
        if (
            outcome.evidence != EvidenceLevel.APPLICATION
            or outcome.status not in (ExecutionStatus.SUCCESS, ExecutionStatus.REJECTED)
            or type(outcome.state_changed) is not bool
            or outcome.cause is not None
            or self.reviewed_at < self.terminal.observed_at
            or outcome.state_changed != (not self.delta.empty)
            or (outcome.status == ExecutionStatus.REJECTED and not self.delta.empty)
        ):
            raise StateError("reconciliation requires conclusive reviewed evidence")


def apply_reconciliation(
    snapshot: StateSnapshot,
    intent: DispatchIntent,
    unknown: TerminalRecord,
    record: ReconciliationRecord,
) -> StateSnapshot:
    """Verify linkage and version without overwriting the historical UNKNOWN outcome."""
    if (
        unknown.key != intent.key
        or unknown.outcome.context != intent.context
        or unknown.outcome.status != ExecutionStatus.UNKNOWN
        or unknown.observed_at < intent.created_at
        or record.scope != intent.scope
        or record.action_digest != intent.action_digest
        or record.expected_version != snapshot.version
        or record.expected_version != intent.expected_version
        or record.terminal.observed_at < unknown.observed_at
    ):
        raise StateError("stale or mismatched reconciliation evidence")
    return apply_terminal(snapshot, intent, record.terminal, record.delta)


class StateStore(Protocol):
    """Serial port; durable adapter must reject duplicates and unresolved scopes."""

    def load(self, scope: StateScope) -> StateSnapshot: ...

    def begin(self, intent: DispatchIntent) -> None: ...

    def commit(
        self, intent: DispatchIntent, terminal: TerminalRecord, delta: StateDelta
    ) -> StateSnapshot: ...

    def unresolved(self, scope: StateScope) -> tuple[DispatchIntent, ...]: ...

    def recover(self, scope: StateScope, observed_at: datetime) -> tuple[DispatchIntent, ...]:
        """Mark abandoned pending intents UNKNOWN before a new serial run; retain blocks."""
        ...

    def reconcile(self, record: ReconciliationRecord) -> StateSnapshot:
        """Commit reviewed evidence separately; never retry the original action."""
        ...
