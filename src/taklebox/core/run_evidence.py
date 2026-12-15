"""Typed offline run evidence and cross-record validation, without execution ports."""

from dataclasses import dataclass, field

from taklebox.core.ledger import (
    MAX_EVENT_COUNT,
    EventKind,
    LedgerEvent,
    OutcomeEvidence,
    check_identity,
)
from taklebox.core.ledger_lifecycle import validate_lifecycle
from taklebox.core.state import (
    ActionKey,
    DispatchIntent,
    ReconciliationRecord,
    StateDelta,
    StateError,
    StateSnapshot,
    TerminalRecord,
    apply_reconciliation,
    apply_terminal,
)

EXPORT_VERSION = 1


@dataclass(frozen=True, slots=True)
class ActionEvidence:
    """Only durable typed metadata and verified deltas, never invocation arguments."""

    intent: DispatchIntent = field(repr=False)
    terminal: TerminalRecord | None = field(default=None, repr=False)
    delta: StateDelta | None = field(default=None, repr=False)
    reconciliation: ReconciliationRecord | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if (
            not isinstance(self.intent, DispatchIntent)
            or (self.terminal is None) != (self.delta is None)
            or (self.terminal is not None and not isinstance(self.terminal, TerminalRecord))
            or (self.delta is not None and not isinstance(self.delta, StateDelta))
            or (
                self.reconciliation is not None
                and (
                    self.terminal is None
                    or not isinstance(self.reconciliation, ReconciliationRecord)
                )
            )
        ):
            raise StateError("invalid exported action evidence")


@dataclass(frozen=True, slots=True)
class RunEvidence:
    """One historical ledger run; baseline does not assert pre-ledger coverage."""

    run_id: str
    baseline: StateSnapshot = field(repr=False)
    events: tuple[LedgerEvent, ...] = field(repr=False)
    actions: tuple[ActionEvidence, ...] = field(repr=False)
    version: int = EXPORT_VERSION


def _check_intent(
    intent: DispatchIntent,
    event: LedgerEvent,
    reviewer: str | None,
) -> None:
    binding = event.binding
    if (
        binding is None
        or intent.scope != event.scope
        or intent.key != ActionKey(event.run_id, binding.action_id)
        or intent.action_digest != binding.action_digest
        or intent.ref != binding.ref
        or intent.action_scope.actor_id != binding.actor_id
        or intent.action_scope.snapshot_digest != binding.snapshot_digest
        or intent.action_scope.config_version != binding.config_version
        or intent.action_scope.policy_version != binding.policy_version
        or intent.action_scope.integration_version != binding.integration_version
        or intent.expected_version != binding.state_version
        or intent.effect != binding.effect
        or intent.created_at != event.observed_at
        or intent.approver_id != reviewer
        or (event.correlation_id is not None and intent.call_id != event.correlation_id)
    ):
        raise StateError("exported dispatch mismatch")


def _outcome(terminal: TerminalRecord) -> OutcomeEvidence:
    outcome = terminal.outcome
    return OutcomeEvidence(outcome.status, outcome.evidence, outcome.state_changed, outcome.cause)


def validate_evidence(evidence: RunEvidence) -> StateSnapshot:
    """Validate all cross-links and reconstruct the historical snapshot.

    Incomplete prefixes retain uncertainty. Never interpret an intent as a send.
    The result is historical data, not an authorization or current state.
    """
    if (
        not isinstance(evidence, RunEvidence)
        or type(evidence.version) is not int
        or evidence.version != EXPORT_VERSION
        or not isinstance(evidence.baseline, StateSnapshot)
        or not isinstance(evidence.events, tuple)
        or not isinstance(evidence.actions, tuple)
        or len(evidence.actions) > MAX_EVENT_COUNT
        or any(not isinstance(action, ActionEvidence) for action in evidence.actions)
    ):
        raise StateError("invalid exported run")
    check_identity(evidence.run_id)
    snapshot = evidence.baseline
    progress = validate_lifecycle(
        evidence.events,
        scope=snapshot.scope,
        run_id=evidence.run_id,
        baseline_version=snapshot.version,
    )
    actions = iter(evidence.actions)
    dispatched: dict[int, ActionEvidence] = {}
    reviewers: dict[int, str] = {}
    committed: set[int] = set()
    reconciled: set[int] = set()
    evidence_ids: set[str] = set()
    calls: set[str] = set()
    classified: dict[int, LedgerEvent] = {}
    invoked: dict[int, LedgerEvent] = {}
    for event in evidence.events:
        attempt = event.attempt
        if attempt is None:
            continue
        if event.kind == EventKind.APPROVAL_CONSUMED:
            if event.reviewer_id is None:
                raise StateError("missing exported reviewer")
            reviewers[attempt] = event.reviewer_id
        elif event.kind == EventKind.DISPATCH_INTENT:
            action = next(actions, None)
            if not isinstance(action, ActionEvidence):
                raise StateError("missing exported dispatch")
            _check_intent(action.intent, event, reviewers.get(attempt))
            if action.intent.expected_version != snapshot.version:
                raise StateError("exported dispatch version mismatch")
            if action.intent.call_id in calls:
                raise StateError("duplicate exported call")
            calls.add(action.intent.call_id)
            dispatched[attempt] = action
        elif event.kind == EventKind.INVOCATION_OBSERVED:
            if event.observed_at < dispatched[attempt].intent.created_at:
                raise StateError("invalid exported invocation time")
            invoked[attempt] = event
        elif event.kind == EventKind.RESULT_CLASSIFIED:
            classified[attempt] = event
        elif event.kind in (EventKind.COMMITTED, EventKind.RECOVERED_UNKNOWN):
            action = dispatched[attempt]
            terminal = action.terminal
            delta = action.delta
            if (
                terminal is None
                or delta is None
                or event.outcome != _outcome(terminal)
                or event.observed_at != terminal.observed_at
            ):
                raise StateError("exported terminal mismatch")
            if event.kind == EventKind.COMMITTED:
                classification = classified.pop(attempt, None)
                if classification is None or classification.observed_at != terminal.observed_at:
                    raise StateError("exported classification mismatch")
            invocation = invoked.pop(attempt, None)
            if invocation is not None and invocation.observed_at > terminal.observed_at:
                raise StateError("exported invocation follows terminal")
            snapshot = apply_terminal(snapshot, action.intent, terminal, delta)
            committed.add(attempt)
        elif event.kind == EventKind.RECONCILED:
            action = dispatched[attempt]
            record = action.reconciliation
            terminal = action.terminal
            if (
                record is None
                or terminal is None
                or event.outcome != _outcome(record.terminal)
                or event.observed_at != record.reviewed_at
                or event.reviewer_id != record.reviewer_id
                or record.evidence_id in evidence_ids
            ):
                raise StateError("exported reconciliation mismatch")
            evidence_ids.add(record.evidence_id)
            snapshot = apply_reconciliation(snapshot, action.intent, terminal, record)
            reconciled.add(attempt)
    if next(actions, None) is not None or classified or invoked:
        raise StateError("extra or partial exported evidence")
    for attempt, action in dispatched.items():
        has_terminal = action.terminal is not None
        has_review = action.reconciliation is not None
        if has_terminal != (attempt in committed) or has_review != (attempt in reconciled):
            raise StateError("unlinked exported evidence")
    if snapshot.version != progress.state_version:
        raise StateError("exported state version mismatch")
    return snapshot
