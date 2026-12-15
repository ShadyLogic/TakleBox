"""Run-owned ledger recording seam; no inference, transport or authorization."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol, runtime_checkable

from taklebox.core.contracts import ExecutionStatus
from taklebox.core.ledger import ActionBinding, EventKind, EventReason, LedgerEvent
from taklebox.core.policy import EffectiveAction
from taklebox.core.state import (
    DispatchIntent,
    ReconciliationRecord,
    StateDelta,
    StateError,
    StateScope,
    StateSnapshot,
    StateStore,
    TerminalRecord,
)


@runtime_checkable
class LedgerStateStore(StateStore, Protocol):
    """Explicit ledger-capable state port, using one atomic storage boundary."""

    def start_ledger_run(self, event: LedgerEvent) -> StateSnapshot: ...

    def append_ledger_events(
        self,
        scope: StateScope,
        run_id: str,
        events: tuple[LedgerEvent, ...],
    ) -> None: ...

    def begin_ledger(
        self,
        intent: DispatchIntent,
        action: EffectiveAction,
        event: LedgerEvent,
    ) -> None: ...

    def commit_ledger(
        self,
        intent: DispatchIntent,
        terminal: TerminalRecord,
        delta: StateDelta,
        *,
        invoked_at: datetime | None = None,
    ) -> StateSnapshot: ...

    def recover_ledger(
        self,
        scope: StateScope,
        observed_at: datetime,
    ) -> tuple[DispatchIntent, ...]: ...

    def reconcile_ledger(self, record: ReconciliationRecord) -> StateSnapshot: ...


_MAX_ENUMERATED_BATCH = 32


class LedgerCoverage(StrEnum):
    NON_LEDGER = "non_ledger"
    NOT_STARTED = "not_started"
    INCOMPLETE = "incomplete"
    STOPPED = "stopped"


class LedgerRun:
    """Serial runtime evidence cursor; the store validates every durable transition."""

    def __init__(self, store: LedgerStateStore, scope: StateScope, run_id: str) -> None:
        self._store = store
        self._scope = scope
        self._run_id = run_id
        self._sequence = 0
        self._attempt: int | None = None
        self._correlation: str | None = None
        self._binding: ActionBinding | None = None
        self._grant: int | None = None
        self._pending = False
        self._stopped = False
        self._failed = False

    def start(self, expected: StateSnapshot) -> None:
        try:
            actual = self._store.start_ledger_run(
                LedgerEvent(self._scope, self._run_id, 1, datetime.now(UTC), EventKind.RUN_STARTED)
            )
            if actual != expected:
                raise StateError("ledger baseline changed")
        except Exception:
            self._failed = True
            raise StateError("ledger admission failed") from None
        self._sequence = 1

    def _append(self, event: LedgerEvent) -> None:
        self._append_many((event,))

    def _append_many(self, events: tuple[LedgerEvent, ...]) -> None:
        if self._failed or self._stopped or self._pending:
            raise StateError("ledger append unavailable")
        try:
            self._store.append_ledger_events(self._scope, self._run_id, events)
        except Exception:
            self._failed = True
            raise StateError("ledger append failed") from None
        self._sequence = events[-1].sequence

    def run_event(
        self,
        kind: EventKind,
        reason: EventReason,
        *,
        batch_count: int | None = None,
    ) -> None:
        self._append(
            LedgerEvent(
                self._scope,
                self._run_id,
                self._sequence + 1,
                datetime.now(UTC),
                kind,
                reason=reason,
                batch_count=batch_count,
            )
        )

    def batch_refused(self, count: int) -> None:
        """Bound individual refusal records; oversized batches retain a known count."""
        sequence = self._sequence + 1
        observed = datetime.now(UTC)
        events = [
            LedgerEvent(
                self._scope,
                self._run_id,
                sequence,
                observed,
                EventKind.BATCH_REFUSED,
                reason=EventReason.LIMIT,
                batch_count=count,
            )
        ]
        if count <= _MAX_ENUMERATED_BATCH:
            for _ in range(count):
                sequence += 1
                events.append(
                    LedgerEvent(
                        self._scope,
                        self._run_id,
                        sequence,
                        observed,
                        EventKind.PROPOSED,
                        attempt=sequence,
                    )
                )
                events.append(
                    LedgerEvent(
                        self._scope,
                        self._run_id,
                        sequence + 1,
                        observed,
                        EventKind.REFUSED,
                        attempt=sequence,
                        reason=EventReason.LIMIT,
                    )
                )
                sequence += 1
        self._append_many(tuple(events))

    def proposed(self, correlation: str) -> None:
        sequence = self._sequence + 1
        self._append(
            LedgerEvent(
                self._scope,
                self._run_id,
                sequence,
                datetime.now(UTC),
                EventKind.PROPOSED,
                attempt=sequence,
                correlation_id=correlation,
            )
        )
        self._attempt = sequence
        self._correlation = correlation

    def validated(self, action: EffectiveAction) -> None:
        self._binding = ActionBinding.from_action(action)
        self.action_event(EventKind.VALIDATED)

    def action_event(
        self,
        kind: EventKind,
        *,
        reason: EventReason | None = None,
        reviewer_id: str | None = None,
    ) -> None:
        source = self._grant if kind == EventKind.APPROVAL_CONSUMED else None
        self._append(
            LedgerEvent(
                self._scope,
                self._run_id,
                self._sequence + 1,
                datetime.now(UTC),
                kind,
                attempt=self._attempt,
                correlation_id=self._correlation,
                binding=self._binding,
                reason=reason,
                reviewer_id=reviewer_id,
                source_sequence=source,
            )
        )
        if kind == EventKind.APPROVAL_GRANTED:
            self._grant = self._sequence
        elif kind in (EventKind.REFUSED, EventKind.POLICY_DENIED, EventKind.APPROVAL_DENIED):
            self._clear_attempt()

    def _clear_attempt(self) -> None:
        self._attempt = None
        self._correlation = None
        self._binding = None
        self._grant = None

    def begin(self, intent: DispatchIntent, action: EffectiveAction) -> None:
        try:
            if self._failed or self._pending or self._stopped:
                raise StateError("ledger dispatch unavailable")
            event = LedgerEvent(
                self._scope,
                self._run_id,
                self._sequence + 1,
                intent.created_at,
                EventKind.DISPATCH_INTENT,
                attempt=self._attempt,
                correlation_id=self._correlation,
                binding=self._binding,
            )
            self._store.begin_ledger(intent, action, event)
        except Exception:
            self._failed = True
            raise StateError("ledger dispatch intent failed") from None
        self._sequence = event.sequence
        self._pending = True

    def commit(
        self,
        intent: DispatchIntent,
        terminal: TerminalRecord,
        delta: StateDelta,
        invoked_at: datetime | None,
    ) -> None:
        try:
            if self._failed or not self._pending:
                raise StateError("ledger terminal unavailable")
            self._store.commit_ledger(intent, terminal, delta, invoked_at=invoked_at)
        except Exception:
            self._failed = True
            raise StateError("ledger terminal failed") from None
        self._sequence += 2 + int(invoked_at is not None)
        self._pending = False
        self._clear_attempt()
        if terminal.outcome.status != ExecutionStatus.SUCCESS:
            self._sequence += 1
            self._stopped = True

    def finish(self, reason: EventReason) -> LedgerCoverage:
        if self._failed or self._pending:
            return LedgerCoverage.INCOMPLETE
        if self._stopped:
            return LedgerCoverage.STOPPED
        if self._sequence == 0:
            return LedgerCoverage.NOT_STARTED
        try:
            if self._attempt is not None:
                refusal = EventReason.INVALID if reason == EventReason.COMPLETE else reason
                self.action_event(EventKind.REFUSED, reason=refusal)
                reason = refusal
            self.run_event(EventKind.RUN_STOPPED, reason)
        except Exception:
            self._failed = True
            return LedgerCoverage.INCOMPLETE
        self._stopped = True
        return LedgerCoverage.STOPPED
