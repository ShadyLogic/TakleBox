"""Pure synthetic lifecycle verification; no provider, transport or store."""

import unittest
from dataclasses import replace
from datetime import UTC, datetime

from taklebox.core.contracts import EvidenceLevel, ExecutionStatus, ToolRef
from taklebox.core.ledger import (
    MAX_EVENT_COUNT,
    ActionBinding,
    EventKind,
    EventReason,
    LedgerError,
    LedgerEvent,
    OutcomeEvidence,
)
from taklebox.core.ledger_lifecycle import validate_lifecycle
from taklebox.core.policy import ActionEffect
from taklebox.core.state import MAX_STATE_VERSION, StateScope

SCOPE = StateScope("agent", "server", "target")
NOW = datetime(2026, 12, 15, tzinfo=UTC)
BINDING = ActionBinding(
    SCOPE,
    "run",
    "actor",
    "action:1",
    ToolRef("server", "tool", "a" * 64),
    "b" * 64,
    "c" * 64,
    "d" * 64,
    "cfg",
    "policy",
    "integration",
    0,
    ActionEffect.MUTATION,
)
SUCCESS = OutcomeEvidence(ExecutionStatus.SUCCESS, EvidenceLevel.APPLICATION, True)
UNKNOWN = OutcomeEvidence(ExecutionStatus.UNKNOWN, EvidenceLevel.NONE, None)
START = LedgerEvent(SCOPE, "run", 1, NOW, EventKind.RUN_STARTED)
PROPOSED = replace(START, sequence=2, kind=EventKind.PROPOSED, attempt=2)
VALIDATED = replace(PROPOSED, sequence=3, kind=EventKind.VALIDATED, binding=BINDING)
REQUIRED = replace(VALIDATED, sequence=4, kind=EventKind.APPROVAL_REQUIRED)
GRANTED = replace(VALIDATED, sequence=5, kind=EventKind.APPROVAL_GRANTED, reviewer_id="operator")
CONSUMED = replace(GRANTED, sequence=6, kind=EventKind.APPROVAL_CONSUMED, source_sequence=5)
INTENT = replace(VALIDATED, sequence=7, kind=EventKind.DISPATCH_INTENT)
INVOKED = replace(INTENT, sequence=8, kind=EventKind.INVOCATION_OBSERVED)
CLASSIFIED = replace(VALIDATED, sequence=9, kind=EventKind.RESULT_CLASSIFIED, outcome=SUCCESS)
COMMITTED = replace(CLASSIFIED, sequence=10, kind=EventKind.COMMITTED, source_sequence=9)
STOP = replace(START, sequence=11, kind=EventKind.RUN_STOPPED, reason=EventReason.COMPLETE)
PREFIX = (START, PROPOSED, VALIDATED, REQUIRED, GRANTED, CONSUMED, INTENT)
FULL = (*PREFIX, INVOKED, CLASSIFIED, COMMITTED, STOP)


def _check(events: tuple[LedgerEvent, ...], *, stopped: bool = False) -> None:
    validate_lifecycle(events, scope=SCOPE, run_id="run", require_stopped=stopped)


class LifecycleTests(unittest.TestCase):
    def test_success_and_every_prefix(self) -> None:
        for size in range(1, len(FULL) + 1):
            with self.subTest(size=size):
                _check(FULL[:size])
        result = validate_lifecycle(FULL, scope=SCOPE, run_id="run", require_stopped=True)
        self.assertTrue(result.stopped)
        self.assertEqual(result.state_version, 1)
        self.assertIsNone(result.pending_attempt)
        self.assertIsNone(result.unresolved_attempt)
        with self.assertRaises(LedgerError):
            _check(FULL[:-1], stopped=True)

    def test_invalid_sequences_and_bindings(self) -> None:
        for stream in (
            (),
            (START, START),
            (START, VALIDATED),
            (
                *FULL[:3],
                replace(REQUIRED, run_id="other", binding=replace(BINDING, run_id="other")),
            ),
            (*FULL[:3], replace(REQUIRED, binding=replace(BINDING, policy_version="changed"))),
            (*FULL[:5], replace(CONSUMED, reviewer_id="other")),
            (*FULL[:5], replace(CONSUMED, source_sequence=4)),
            (*FULL[:6], replace(INTENT, binding=replace(BINDING, state_version=1))),
            (*FULL[:9], replace(COMMITTED, source_sequence=8)),
            (*FULL[:9], replace(COMMITTED, outcome=UNKNOWN)),
            (*FULL, replace(STOP, sequence=12)),
            (START,) * (MAX_EVENT_COUNT + 1),
        ):
            with self.subTest(length=len(stream)), self.assertRaises(LedgerError):
                _check(stream)
        with self.assertRaises(LedgerError):
            validate_lifecycle(FULL, scope=StateScope("other", "server", "target"), run_id="run")

    def test_no_approval_bypass_or_false_invocation(self) -> None:
        for stream in (
            (START, PROPOSED, VALIDATED, replace(INTENT, sequence=4)),
            (START, PROPOSED, VALIDATED, replace(REQUIRED, kind=EventKind.POLICY_ALLOWED)),
            (*FULL[:4], replace(INTENT, sequence=5)),
            (*FULL[:5], replace(INTENT, sequence=6)),
            (*PREFIX, replace(CLASSIFIED, sequence=8)),
            (*PREFIX, replace(COMMITTED, sequence=8, source_sequence=7)),
            (*PREFIX, replace(STOP, sequence=8)),
        ):
            with self.subTest(length=len(stream)), self.assertRaises(LedgerError):
                _check(stream)
        destructive = replace(BINDING, effect=ActionEffect.DESTRUCTIVE)
        with self.assertRaises(LedgerError):
            _check(
                (
                    START,
                    PROPOSED,
                    replace(VALIDATED, binding=destructive),
                    replace(REQUIRED, binding=destructive),
                )
            )

    def test_readonly_and_refusal_paths(self) -> None:
        read = replace(BINDING, effect=ActionEffect.READ_ONLY)
        validated = replace(VALIDATED, binding=read)
        allowed = replace(validated, sequence=4, kind=EventKind.POLICY_ALLOWED)
        intent = replace(allowed, sequence=5, kind=EventKind.DISPATCH_INTENT)
        local = OutcomeEvidence(ExecutionStatus.DENIED, EvidenceLevel.NONE, False)
        classified = replace(intent, sequence=6, kind=EventKind.RESULT_CLASSIFIED, outcome=local)
        committed = replace(classified, sequence=7, kind=EventKind.COMMITTED, source_sequence=6)
        stop = replace(STOP, sequence=8, reason=EventReason.POLICY)
        _check((START, PROPOSED, validated, allowed, intent, classified, committed, stop))
        refused = replace(PROPOSED, sequence=3, kind=EventKind.REFUSED, reason=EventReason.INVALID)
        _check((START, PROPOSED, refused, replace(stop, sequence=4)))
        with self.assertRaises(LedgerError):
            _check((START, PROPOSED, refused, replace(STOP, sequence=4)))
        denied = replace(GRANTED, kind=EventKind.APPROVAL_DENIED, reason=EventReason.APPROVAL)
        _check((*FULL[:4], denied, replace(stop, sequence=6)))
        with self.assertRaises(LedgerError):
            _check((*FULL[:4], denied, CONSUMED))

    def test_recovery_preserves_unknown_and_never_restarts(self) -> None:
        pending_stop = replace(STOP, sequence=8, reason=EventReason.STORAGE)
        pending = (*PREFIX, pending_stop)
        result = validate_lifecycle(pending, scope=SCOPE, run_id="run", require_stopped=True)
        self.assertEqual(result.pending_attempt, 2)
        recovered = replace(
            INTENT,
            sequence=9,
            kind=EventKind.RECOVERED_UNKNOWN,
            reason=EventReason.UNCERTAIN,
            outcome=UNKNOWN,
            source_sequence=7,
        )
        stream = (*pending, recovered)
        result = validate_lifecycle(stream, scope=SCOPE, run_id="run")
        self.assertIsNone(result.pending_attempt)
        self.assertEqual(result.unresolved_attempt, 2)
        review = replace(
            recovered,
            sequence=10,
            kind=EventKind.RECONCILED,
            reason=None,
            outcome=SUCCESS,
            reviewer_id="reviewer",
            source_sequence=9,
        )
        resolved = validate_lifecycle((*stream, review), scope=SCOPE, run_id="run")
        self.assertEqual(resolved.state_version, 1)
        self.assertIsNone(resolved.unresolved_attempt)
        self.assertTrue(resolved.stopped)
        for bad in (
            (*stream, replace(review, source_sequence=7)),
            (*stream, replace(review, binding=replace(BINDING, action_digest="e" * 64))),
            (*stream, review, replace(review, sequence=11)),
            (*stream, review, replace(PROPOSED, sequence=11, attempt=11)),
        ):
            with self.subTest(length=len(bad)), self.assertRaises(LedgerError):
                _check(bad)
        _check((*PREFIX, replace(recovered, sequence=8)))

    def test_committed_unknown_and_state_version(self) -> None:
        classified = replace(CLASSIFIED, outcome=UNKNOWN)
        committed = replace(COMMITTED, outcome=UNKNOWN)
        stream = (*PREFIX, INVOKED, classified, committed)
        result = validate_lifecycle(stream, scope=SCOPE, run_id="run")
        self.assertEqual(result.unresolved_attempt, 2)
        with self.assertRaises(LedgerError):
            _check((*stream, replace(PROPOSED, sequence=11, attempt=11)))
        review = replace(
            committed,
            sequence=11,
            kind=EventKind.RECONCILED,
            outcome=SUCCESS,
            reviewer_id="reviewer",
            source_sequence=10,
        )
        _check((*stream, review))
        second = replace(PROPOSED, sequence=11, attempt=11)
        for binding in (
            replace(BINDING, state_version=1),
            replace(BINDING, action_id="action:2"),
        ):
            with self.assertRaises(LedgerError):
                _check(
                    (
                        *FULL[:-1],
                        second,
                        replace(VALIDATED, sequence=12, attempt=11, binding=binding),
                    )
                )
        updated = replace(BINDING, action_id="action:2", state_version=1)
        _check((*FULL[:-1], second, replace(VALIDATED, sequence=12, attempt=11, binding=updated)))
        exhausted = replace(BINDING, state_version=MAX_STATE_VERSION)
        with self.assertRaises(LedgerError):
            _check((START, PROPOSED, *(replace(e, binding=exhausted) for e in FULL[2:-1])))

    def test_batch_refusals_cannot_dispatch(self) -> None:
        batch = replace(
            START,
            sequence=2,
            kind=EventKind.BATCH_REFUSED,
            reason=EventReason.LIMIT,
            batch_count=2,
        )
        proposal = replace(PROPOSED, sequence=3, attempt=3)
        refused = replace(proposal, sequence=4, kind=EventKind.REFUSED, reason=EventReason.LIMIT)
        _check(
            (START, batch, proposal, refused, replace(STOP, sequence=5, reason=EventReason.LIMIT))
        )
        with self.assertRaises(LedgerError):
            _check((START, batch, proposal, replace(VALIDATED, sequence=4, attempt=3)))

        second = replace(proposal, sequence=5, attempt=5)
        second_refusal = replace(refused, sequence=6, attempt=5)
        with self.assertRaises(LedgerError):
            _check(
                (
                    START,
                    batch,
                    proposal,
                    refused,
                    second,
                    second_refusal,
                    replace(proposal, sequence=7, attempt=7),
                )
            )

    def test_correlation_and_post_invocation_evidence(self) -> None:
        proposed = replace(PROPOSED, correlation_id="operation")
        wrong = replace(VALIDATED, correlation_id="different")
        with self.assertRaises(LedgerError):
            _check((START, proposed, wrong))
        rejection = OutcomeEvidence(ExecutionStatus.REJECTED, EvidenceLevel.PROTOCOL, False)
        with self.assertRaises(LedgerError):
            _check((*PREFIX, INVOKED, replace(CLASSIFIED, outcome=rejection)))
        denial = OutcomeEvidence(ExecutionStatus.DENIED, EvidenceLevel.NONE, False)
        with self.assertRaises(LedgerError):
            _check((*PREFIX, INVOKED, replace(CLASSIFIED, outcome=denial)))
