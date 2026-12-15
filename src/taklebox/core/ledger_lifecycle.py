"""Pure bounded validation of one serial run's ledger history, not authorization."""

from dataclasses import dataclass

from taklebox.core.contracts import EvidenceLevel, ExecutionStatus
from taklebox.core.ledger import (
    MAX_EVENT_COUNT,
    ActionBinding,
    EventKind,
    EventReason,
    LedgerError,
    LedgerEvent,
)
from taklebox.core.policy import ActionEffect
from taklebox.core.state import MAX_STATE_VERSION, StateScope


@dataclass(frozen=True, slots=True)
class LedgerProgress:
    """Validated prefix summary; incomplete history is not a successful run."""

    last_sequence: int
    stopped: bool
    halted: bool
    pending_attempt: int | None
    unresolved_attempt: int | None
    state_version: int | None


@dataclass(slots=True)
class _Attempt:
    proposal: LedgerEvent
    last: LedgerEvent
    binding: ActionBinding | None = None
    correlation: str | None = None
    approval: LedgerEvent | None = None
    intent: LedgerEvent | None = None
    invoked: bool = False


def _invalid() -> LedgerError:
    return LedgerError("invalid ledger lifecycle")


def _advance_version(version: int, event: LedgerEvent) -> int:
    if event.outcome is None:
        raise _invalid()
    if event.outcome.state_changed is True:
        if (
            event.outcome.status != ExecutionStatus.SUCCESS
            or event.outcome.evidence != EvidenceLevel.APPLICATION
            or version == MAX_STATE_VERSION
        ):
            raise _invalid()
        return version + 1
    return version


_PRE_INTENT = frozenset(
    {
        EventKind.PROPOSED,
        EventKind.VALIDATED,
        EventKind.POLICY_ALLOWED,
        EventKind.APPROVAL_REQUIRED,
        EventKind.APPROVAL_GRANTED,
        EventKind.APPROVAL_CONSUMED,
    }
)
_PENDING = frozenset({EventKind.DISPATCH_INTENT, EventKind.INVOCATION_OBSERVED})
_UNCERTAIN_STOPS = frozenset(
    {EventReason.UNCERTAIN, EventReason.STORAGE, EventReason.CANCELLED, EventReason.TIMEOUT}
)
_RECOVERY_KINDS = frozenset({EventKind.RECOVERED_UNKNOWN, EventKind.RECONCILED})


def validate_lifecycle(
    events: tuple[LedgerEvent, ...],
    *,
    scope: StateScope,
    run_id: str,
    require_stopped: bool = False,
    baseline_version: int | None = None,
) -> LedgerProgress:
    """Validate contiguous exact-scope history, including an incomplete crash prefix.

    Sequence is authoritative order; wall-clock UTC observations are not a
    monotonic clock. Callers must establish a trusted baseline and persist whole
    intent/terminal/recovery transactions. A structurally valid prefix is not
    proof of a durable commit, authorization or external effect.
    """
    if (
        not isinstance(events, tuple)
        or not 1 <= len(events) <= MAX_EVENT_COUNT
        or not isinstance(scope, StateScope)
        or type(require_stopped) is not bool
        or (
            baseline_version is not None
            and (
                type(baseline_version) is not int or not 0 <= baseline_version <= MAX_STATE_VERSION
            )
        )
    ):
        raise _invalid()
    active: _Attempt | None = None
    unresolved: tuple[_Attempt, LedgerEvent] | None = None
    actions: set[str] = set()
    version = baseline_version
    stopped = False
    halted = False
    batch_remaining = 0
    for sequence, event in enumerate(events, 1):
        if (
            not isinstance(event, LedgerEvent)
            or event.scope != scope
            or event.run_id != run_id
            or event.sequence != sequence
        ):
            raise _invalid()
        kind = event.kind
        if sequence == 1:
            if kind != EventKind.RUN_STARTED:
                raise _invalid()
            continue
        if (
            kind == EventKind.RUN_STARTED
            or (stopped and kind not in _RECOVERY_KINDS)
            or (event.reason == EventReason.COMPLETE and kind != EventKind.RUN_STOPPED)
        ):
            raise _invalid()
        if kind == EventKind.RUN_STOPPED:
            if active is not None:
                if active.last.kind not in _PENDING or event.reason not in _UNCERTAIN_STOPS:
                    raise _invalid()
            if event.reason == EventReason.COMPLETE and (halted or unresolved is not None):
                raise _invalid()
            stopped = True
            halted = True
            batch_remaining = 0
            continue
        if kind in (EventKind.PROVIDER_FAILED, EventKind.BATCH_REFUSED):
            if active is not None or halted or unresolved is not None:
                raise _invalid()
            halted = True
            if kind == EventKind.BATCH_REFUSED:
                if event.reason != EventReason.LIMIT or event.batch_count is None:
                    raise _invalid()
                batch_remaining = event.batch_count
            continue
        if kind == EventKind.PROPOSED:
            if active is not None or unresolved is not None or (halted and batch_remaining == 0):
                raise _invalid()
            if halted:
                batch_remaining -= 1
            active = _Attempt(event, event, correlation=event.correlation_id)
            continue
        if kind == EventKind.RECONCILED:
            if unresolved is None or active is not None:
                raise _invalid()
            old, unknown = unresolved
            if (
                event.attempt != old.proposal.sequence
                or event.binding != old.binding
                or event.source_sequence != unknown.sequence
                or event.correlation_id != old.correlation
                or event.outcome is None
                or event.outcome.cause is not None
                or version is None
                or old.binding is None
                or version != old.binding.state_version
            ):
                raise _invalid()
            version = _advance_version(version, event)
            unresolved = None
            continue
        if active is None or event.attempt != active.proposal.sequence:
            raise _invalid()
        if event.correlation_id is not None:
            if active.correlation is not None and active.correlation != event.correlation_id:
                raise _invalid()
            active.correlation = event.correlation_id
        previous = active.last.kind
        if kind == EventKind.VALIDATED:
            binding = event.binding
            if (
                previous != EventKind.PROPOSED
                or halted
                or binding is None
                or binding.action_id in actions
                or (version is not None and binding.state_version != version)
            ):
                raise _invalid()
            actions.add(binding.action_id)
            active.binding = binding
            version = binding.state_version
        elif kind == EventKind.REFUSED:
            if (
                previous not in _PRE_INTENT
                or event.binding != active.binding
                or (halted and event.reason != EventReason.LIMIT)
            ):
                raise _invalid()
            # After a rejected batch, additional bounded proposal/refusal pairs
            # may record members of that same batch, never validate or dispatch.
            active = None
            halted = True
            continue
        else:
            binding = active.binding
            if binding is None or event.binding != binding:
                raise _invalid()
            if kind == EventKind.POLICY_ALLOWED:
                if previous != EventKind.VALIDATED or binding.effect != ActionEffect.READ_ONLY:
                    raise _invalid()
            elif kind == EventKind.POLICY_DENIED:
                if previous != EventKind.VALIDATED:
                    raise _invalid()
                active = None
                halted = True
                continue
            elif kind == EventKind.APPROVAL_REQUIRED:
                if previous != EventKind.VALIDATED or binding.effect == ActionEffect.DESTRUCTIVE:
                    raise _invalid()
            elif kind in (EventKind.APPROVAL_GRANTED, EventKind.APPROVAL_DENIED):
                if previous != EventKind.APPROVAL_REQUIRED:
                    raise _invalid()
                if kind == EventKind.APPROVAL_DENIED:
                    active = None
                    halted = True
                    continue
                active.approval = event
            elif kind == EventKind.APPROVAL_CONSUMED:
                approval = active.approval
                if (
                    previous != EventKind.APPROVAL_GRANTED
                    or approval is None
                    or event.source_sequence != approval.sequence
                    or event.reviewer_id != approval.reviewer_id
                ):
                    raise _invalid()
            elif kind == EventKind.DISPATCH_INTENT:
                if (
                    previous not in (EventKind.POLICY_ALLOWED, EventKind.APPROVAL_CONSUMED)
                    or binding.effect == ActionEffect.DESTRUCTIVE
                    or halted
                ):
                    raise _invalid()
                active.intent = event
            elif kind == EventKind.INVOCATION_OBSERVED:
                if previous != EventKind.DISPATCH_INTENT or halted:
                    raise _invalid()
                active.invoked = True
            elif kind == EventKind.RESULT_CLASSIFIED:
                outcome = event.outcome
                if (
                    previous not in _PENDING
                    or halted
                    or outcome is None
                    or (not active.invoked and outcome.evidence != EvidenceLevel.NONE)
                    or (
                        active.invoked
                        and outcome.status in (ExecutionStatus.DENIED, ExecutionStatus.INVALID)
                    )
                    or (
                        active.invoked
                        and outcome.status
                        in (
                            ExecutionStatus.REJECTED,
                            ExecutionStatus.TIMEOUT,
                            ExecutionStatus.UNAVAILABLE,
                        )
                        and outcome.evidence != EvidenceLevel.APPLICATION
                    )
                ):
                    raise _invalid()
            elif kind == EventKind.COMMITTED:
                if (
                    previous != EventKind.RESULT_CLASSIFIED
                    or event.source_sequence != active.last.sequence
                    or event.outcome != active.last.outcome
                    or event.outcome is None
                    or version is None
                ):
                    raise _invalid()
                version = _advance_version(version, event)
                if event.outcome.status == ExecutionStatus.UNKNOWN:
                    unresolved = (active, event)
                if event.outcome.status != ExecutionStatus.SUCCESS:
                    halted = True
                active = None
                continue
            elif kind == EventKind.RECOVERED_UNKNOWN:
                if (
                    previous not in _PENDING
                    or active.intent is None
                    or event.source_sequence != active.intent.sequence
                    or event.outcome is None
                    or event.outcome.evidence != EvidenceLevel.NONE
                ):
                    raise _invalid()
                unresolved = (active, event)
                active = None
                halted = True
                continue
            else:
                raise _invalid()
        active.last = event
    if require_stopped and not stopped:
        raise _invalid()
    return LedgerProgress(
        len(events),
        stopped,
        halted,
        None if active is None else active.proposal.sequence,
        None if unresolved is None else unresolved[0].proposal.sequence,
        version,
    )
