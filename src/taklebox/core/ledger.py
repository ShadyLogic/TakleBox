"""Closed, sanitized ledger value contracts; no dispatch, storage or authorization."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

from taklebox.core.contracts import EvidenceLevel, ExecutionStatus, FailureKind, ToolRef
from taklebox.core.policy import ActionEffect, EffectiveAction
from taklebox.core.state import MAX_STATE_VERSION, StateScope

LEDGER_VERSION = 1
MAX_EVENT_COUNT = 16384
MAX_METADATA_BYTES = 1024
MAX_EVENT_BYTES = 65536
MAX_QUERY_PAGE = 256
MAX_EXPORT_BYTES = 16777216


class LedgerError(ValueError):
    """Fixed ledger diagnostic; never includes input values."""


def check_identity(value: str) -> None:
    try:
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value.encode("utf-8")) > MAX_METADATA_BYTES
            or any(ord(char) < 32 or ord(char) == 127 for char in value)
        ):
            raise LedgerError("invalid ledger identity")
    except UnicodeError:
        raise LedgerError("invalid ledger identity") from None


def _number(value: int, low: int, high: int) -> None:
    if type(value) is not int or not low <= value <= high:
        raise LedgerError("invalid ledger number")


def _digest(value: str) -> None:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(char not in "0123456789abcdef" for char in value)
    ):
        raise LedgerError("invalid ledger digest")


class EventKind(StrEnum):
    RUN_STARTED = "run_started"
    RUN_STOPPED = "run_stopped"
    PROVIDER_FAILED = "provider_failed"
    BATCH_REFUSED = "batch_refused"
    PROPOSED = "proposed"
    VALIDATED = "validated"
    REFUSED = "refused"
    POLICY_ALLOWED = "policy_allowed"
    POLICY_DENIED = "policy_denied"
    APPROVAL_REQUIRED = "approval_required"
    APPROVAL_GRANTED = "approval_granted"
    APPROVAL_DENIED = "approval_denied"
    APPROVAL_CONSUMED = "approval_consumed"
    DISPATCH_INTENT = "dispatch_intent"
    INVOCATION_OBSERVED = "invocation_observed"
    RESULT_CLASSIFIED = "result_classified"
    COMMITTED = "committed"
    RECOVERED_UNKNOWN = "recovered_unknown"
    RECONCILED = "reconciled"


class EventReason(StrEnum):
    COMPLETE = "complete"
    INVALID = "invalid"
    DUPLICATE = "duplicate"
    UNKNOWN_TOOL = "unknown_tool"
    LIMIT = "limit"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    PROVIDER = "provider"
    POLICY = "policy"
    APPROVAL = "approval"
    STALE = "stale"
    STORAGE = "storage"
    UNCERTAIN = "uncertain"
    REJECTED = "rejected"
    UNAVAILABLE = "unavailable"
    MALFORMED = "malformed"
    SECRET_BINDING = "secret_binding"
    NO_GRANT = "no_grant"
    EFFECT_MISMATCH = "effect_mismatch"
    DESTRUCTIVE = "destructive"
    EXPIRED = "expired"


@dataclass(frozen=True, slots=True)
class ActionBinding:
    """Trusted validated action metadata, not arguments or a reusable approval."""

    scope: StateScope = field(repr=False)
    run_id: str = field(repr=False)
    actor_id: str = field(repr=False)
    action_id: str
    ref: ToolRef = field(repr=False)
    action_digest: str = field(repr=False)
    snapshot_digest: str = field(repr=False)
    policy_digest: str = field(repr=False)
    config_version: str = field(repr=False)
    policy_version: str = field(repr=False)
    integration_version: str = field(repr=False)
    state_version: int
    effect: ActionEffect

    def __post_init__(self) -> None:
        if (
            not isinstance(self.scope, StateScope)
            or not isinstance(self.ref, ToolRef)
            or not isinstance(self.effect, ActionEffect)
            or self.ref.server_id != self.scope.server_id
        ):
            raise LedgerError("invalid ledger action binding")
        for value in (
            self.scope.agent_id,
            self.scope.server_id,
            self.scope.destination,
            self.run_id,
            self.actor_id,
            self.action_id,
            self.ref.server_id,
            self.ref.name,
            self.config_version,
            self.policy_version,
            self.integration_version,
        ):
            check_identity(value)
        for digest in (
            self.ref.schema_digest,
            self.action_digest,
            self.snapshot_digest,
            self.policy_digest,
        ):
            _digest(digest)
        _number(self.state_version, 0, MAX_STATE_VERSION)

    @classmethod
    def from_action(cls, action: EffectiveAction) -> "ActionBinding":
        """Copy only trusted prepared metadata; caller must establish validation."""
        try:
            version = int(action.scope.state_version)
            if str(version) != action.scope.state_version:
                raise LedgerError("invalid ledger state version")
            return cls(
                StateScope(action.scope.agent_id, action.ref.server_id, action.destination),
                action.scope.run_id,
                action.scope.actor_id,
                action.action_id,
                action.ref,
                action.digest(),
                action.scope.snapshot_digest,
                action.policy_digest,
                action.scope.config_version,
                action.scope.policy_version,
                action.scope.integration_version,
                version,
                action.effect,
            )
        except (ValueError, TypeError, AttributeError, OverflowError):
            raise LedgerError("invalid ledger action binding") from None


@dataclass(frozen=True, slots=True)
class OutcomeEvidence:
    """Sanitized classification without provider payload or monotonic deadline."""

    status: ExecutionStatus
    evidence: EvidenceLevel
    state_changed: bool | None
    cause: FailureKind | None = None

    def __post_init__(self) -> None:
        if (
            not isinstance(self.status, ExecutionStatus)
            or not isinstance(self.evidence, EvidenceLevel)
            or (self.state_changed is not None and type(self.state_changed) is not bool)
            or (self.cause is not None and not isinstance(self.cause, FailureKind))
        ):
            raise LedgerError("invalid ledger outcome")
        if self.status in (ExecutionStatus.DENIED, ExecutionStatus.INVALID):
            if self.evidence != EvidenceLevel.NONE or self.state_changed is not False:
                raise LedgerError("invalid refusal evidence")
        if (
            self.status
            in (ExecutionStatus.REJECTED, ExecutionStatus.TIMEOUT, ExecutionStatus.UNAVAILABLE)
            and self.state_changed is not False
        ):
            raise LedgerError("invalid failure evidence")
        if self.status == ExecutionStatus.REJECTED and self.evidence == EvidenceLevel.NONE:
            raise LedgerError("missing rejection evidence")
        if self.status == ExecutionStatus.UNKNOWN and self.state_changed is not None:
            raise LedgerError("invalid uncertain evidence")
        if self.status == ExecutionStatus.SUCCESS and (
            self.evidence == EvidenceLevel.NONE
            or (self.evidence == EvidenceLevel.PROTOCOL and self.state_changed is not None)
            or (self.evidence == EvidenceLevel.APPLICATION and self.state_changed is None)
            or self.cause is not None
        ):
            raise LedgerError("invalid success evidence")


_RUN_KINDS = frozenset(
    {
        EventKind.RUN_STARTED,
        EventKind.RUN_STOPPED,
        EventKind.PROVIDER_FAILED,
        EventKind.BATCH_REFUSED,
    }
)
_BINDING_KINDS = frozenset(
    {
        EventKind.VALIDATED,
        EventKind.POLICY_ALLOWED,
        EventKind.POLICY_DENIED,
        EventKind.APPROVAL_REQUIRED,
        EventKind.APPROVAL_GRANTED,
        EventKind.APPROVAL_DENIED,
        EventKind.APPROVAL_CONSUMED,
        EventKind.DISPATCH_INTENT,
        EventKind.INVOCATION_OBSERVED,
        EventKind.RESULT_CLASSIFIED,
        EventKind.COMMITTED,
        EventKind.RECOVERED_UNKNOWN,
        EventKind.RECONCILED,
    }
)
_REASON_KINDS = frozenset(
    {
        EventKind.RUN_STOPPED,
        EventKind.PROVIDER_FAILED,
        EventKind.BATCH_REFUSED,
        EventKind.REFUSED,
        EventKind.POLICY_DENIED,
        EventKind.APPROVAL_DENIED,
        EventKind.RECOVERED_UNKNOWN,
    }
)
_REVIEW_KINDS = frozenset(
    {
        EventKind.APPROVAL_GRANTED,
        EventKind.APPROVAL_DENIED,
        EventKind.APPROVAL_CONSUMED,
        EventKind.RECONCILED,
    }
)
_OUTCOME_KINDS = frozenset(
    {
        EventKind.RESULT_CLASSIFIED,
        EventKind.COMMITTED,
        EventKind.RECOVERED_UNKNOWN,
        EventKind.RECONCILED,
    }
)
_SOURCE_KINDS = frozenset(
    {
        EventKind.APPROVAL_CONSUMED,
        EventKind.COMMITTED,
        EventKind.RECOVERED_UNKNOWN,
        EventKind.RECONCILED,
    }
)


@dataclass(frozen=True, slots=True)
class LedgerEvent:
    """Closed discriminated record. Identity is (scope, run_id, sequence).

    All strings are trusted runtime/configuration metadata, never raw model IDs,
    provider text or unreviewed remote metadata. Attempt ID is the runtime-owned
    sequence of PROPOSED; source_sequence refers to evidence in the original run.
    Local structural validity is not lifecycle validity or execution authority.
    """

    scope: StateScope = field(repr=False)
    run_id: str = field(repr=False)
    sequence: int
    observed_at: datetime
    kind: EventKind
    attempt: int | None = None
    correlation_id: str | None = field(default=None, repr=False)
    binding: ActionBinding | None = field(default=None, repr=False)
    reason: EventReason | None = None
    reviewer_id: str | None = field(default=None, repr=False)
    outcome: OutcomeEvidence | None = None
    source_sequence: int | None = None
    batch_count: int | None = None
    version: int = LEDGER_VERSION

    def __post_init__(self) -> None:
        if (
            not isinstance(self.scope, StateScope)
            or not isinstance(self.kind, EventKind)
            or not isinstance(self.observed_at, datetime)
            or self.observed_at.tzinfo != UTC
            or type(self.version) is not int
            or self.version != LEDGER_VERSION
        ):
            raise LedgerError("invalid ledger event")
        _number(self.sequence, 1, MAX_EVENT_COUNT)
        for value in (
            self.scope.agent_id,
            self.scope.server_id,
            self.scope.destination,
            self.run_id,
        ):
            check_identity(value)
        if self.correlation_id is not None:
            check_identity(self.correlation_id)
        if self.kind in _RUN_KINDS:
            if self.attempt is not None:
                raise LedgerError("unexpected ledger attempt")
        elif self.attempt is None:
            raise LedgerError("missing ledger attempt")
        else:
            _number(self.attempt, 1, self.sequence)
            if (self.attempt == self.sequence) != (self.kind == EventKind.PROPOSED):
                raise LedgerError("invalid ledger attempt")
        if (self.sequence == 1) != (self.kind == EventKind.RUN_STARTED):
            raise LedgerError("invalid run start")
        if self.kind in _BINDING_KINDS and self.binding is None:
            raise LedgerError("missing ledger binding")
        if self.binding is not None and (
            not isinstance(self.binding, ActionBinding)
            or self.binding.scope != self.scope
            or self.binding.run_id != self.run_id
            or (self.kind not in _BINDING_KINDS and self.kind != EventKind.REFUSED)
        ):
            raise LedgerError("invalid ledger binding")
        if (self.kind in _REASON_KINDS) != isinstance(self.reason, EventReason):
            raise LedgerError("invalid ledger reason")
        if self.reason is not None and not isinstance(self.reason, EventReason):
            raise LedgerError("invalid ledger reason")
        if (self.kind in _REVIEW_KINDS) != (self.reviewer_id is not None):
            raise LedgerError("invalid ledger reviewer")
        if self.reviewer_id is not None:
            check_identity(self.reviewer_id)
        if (self.kind in _OUTCOME_KINDS) != isinstance(self.outcome, OutcomeEvidence):
            raise LedgerError("invalid ledger outcome")
        if self.outcome is not None and not isinstance(self.outcome, OutcomeEvidence):
            raise LedgerError("invalid ledger outcome")
        if self.kind == EventKind.RECOVERED_UNKNOWN and (
            self.outcome is None
            or self.outcome.status != ExecutionStatus.UNKNOWN
            or self.reason != EventReason.UNCERTAIN
        ):
            raise LedgerError("invalid recovery evidence")
        if self.kind == EventKind.RECONCILED and (
            self.outcome is None
            or self.outcome.evidence != EvidenceLevel.APPLICATION
            or self.outcome.status not in (ExecutionStatus.SUCCESS, ExecutionStatus.REJECTED)
        ):
            raise LedgerError("invalid reconciliation evidence")
        if (self.kind in _SOURCE_KINDS) != (self.source_sequence is not None):
            raise LedgerError("invalid ledger source")
        if self.source_sequence is not None:
            _number(self.source_sequence, 1, self.sequence - 1)
            if self.attempt is None or self.source_sequence <= self.attempt:
                raise LedgerError("invalid ledger source")
        if (self.kind == EventKind.BATCH_REFUSED) != (self.batch_count is not None):
            raise LedgerError("invalid ledger batch")
        if self.batch_count is not None:
            _number(self.batch_count, 1, MAX_STATE_VERSION)
