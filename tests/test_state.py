"""Synthetic state, intent and optimistic transition contracts."""

import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from taklebox.core.approval import ApprovalRecord, OperatorDecision
from taklebox.core.contracts import (
    EvidenceLevel,
    ExecutionOutcome,
    ExecutionStatus,
    JsonObject,
    OperationContext,
    ToolRef,
)
from taklebox.core.credentials import SecretRef, SecretScope
from taklebox.core.policy import ActionEffect, ActionScope, EffectiveAction
from taklebox.core.state import (
    MAX_STATE_FIELDS,
    MAX_STATE_VERSION,
    ActionKey,
    DispatchIntent,
    Fact,
    StateDelta,
    StateError,
    StateScope,
    StateSnapshot,
    TerminalRecord,
    apply_terminal,
)

SCOPE = StateScope("agent", "alpha", "target")
SNAPSHOT = StateSnapshot(SCOPE)
REF = ToolRef("alpha", "capture", "a" * 64)
TARGET = SecretScope("agent", ToolRef("alpha", "use", "b" * 64), "target", "managed")
REFERENCE = SecretRef("fixture-ref", TARGET, 1)
ACTION_SCOPE = ActionScope("actor", "agent", "run", "c" * 64, "cfg", "pol", "int", "0")
ACTION = EffectiveAction(
    ACTION_SCOPE, "d" * 64, "action", "call", REF, "target", JsonObject(), ActionEffect.READ_ONLY
)
CONTEXT = OperationContext("run", "operation", 100)
NOW = datetime(2026, 12, 15, tzinfo=UTC)
INTENT = DispatchIntent.from_action(ACTION, SNAPSHOT, CONTEXT, NOW)
SUCCESS = TerminalRecord(
    INTENT.key,
    ExecutionOutcome(CONTEXT, ExecutionStatus.SUCCESS, EvidenceLevel.APPLICATION, True),
    NOW + timedelta(seconds=1),
)
DELTA = StateDelta((Fact("ready", True), Fact("count", 1)), (REFERENCE,))


def _approval(action: EffectiveAction) -> ApprovalRecord:
    return ApprovalRecord(
        1,
        "operator",
        action.scope.run_id,
        action.action_id,
        action.call_id,
        action.digest(),
        OperatorDecision.APPROVE,
        1,
        10,
    )


class StateTests(unittest.TestCase):
    def test_verified_change_records_reference_and_provenance(self) -> None:
        updated = apply_terminal(SNAPSHOT, INTENT, SUCCESS, DELTA)
        self.assertEqual(updated.version, 1)
        self.assertEqual(SNAPSHOT.version, 0)
        self.assertEqual(len(SNAPSHOT.facts), 0)
        self.assertEqual(tuple(item.fact for item in updated.facts), DELTA.facts)
        self.assertTrue(all(item.source == INTENT.key for item in updated.facts))
        self.assertEqual(updated.references[0].source, INTENT.key)
        self.assertTrue(updated.contains_references((REFERENCE,)))
        self.assertFalse(updated.contains_references((replace(REFERENCE, generation=2),)))
        self.assertFalse(SNAPSHOT.contains_references((REFERENCE,)))

    def test_nonverified_outcomes_never_advance_state(self) -> None:
        for status, evidence, changed in (
            (ExecutionStatus.SUCCESS, EvidenceLevel.PROTOCOL, None),
            (ExecutionStatus.SUCCESS, EvidenceLevel.APPLICATION, False),
            (ExecutionStatus.UNKNOWN, EvidenceLevel.APPLICATION, None),
            (ExecutionStatus.REJECTED, EvidenceLevel.APPLICATION, False),
            (ExecutionStatus.DENIED, EvidenceLevel.NONE, False),
        ):
            with self.subTest(status=status, evidence=evidence):
                terminal = replace(
                    SUCCESS, outcome=ExecutionOutcome(CONTEXT, status, evidence, changed)
                )
                self.assertIs(apply_terminal(SNAPSHOT, INTENT, terminal, StateDelta()), SNAPSHOT)
                with self.assertRaises(StateError):
                    apply_terminal(SNAPSHOT, INTENT, terminal, DELTA)
        with self.assertRaises(StateError):
            apply_terminal(SNAPSHOT, INTENT, SUCCESS, StateDelta())

    def test_stale_and_mismatched_transitions(self) -> None:
        updated = apply_terminal(SNAPSHOT, INTENT, SUCCESS, DELTA)
        with self.assertRaises(StateError):
            apply_terminal(updated, INTENT, SUCCESS, DELTA)
        for terminal in (
            replace(SUCCESS, key=ActionKey("run", "other")),
            replace(SUCCESS, observed_at=NOW - timedelta(seconds=1)),
            replace(
                SUCCESS,
                outcome=replace(SUCCESS.outcome, context=replace(CONTEXT, correlation_id="other")),
            ),
        ):
            with self.subTest(terminal=terminal), self.assertRaises(StateError):
                apply_terminal(SNAPSHOT, INTENT, terminal, DELTA)
        for scope in (
            replace(TARGET, agent_id="other"),
            replace(TARGET, ref=replace(TARGET.ref, server_id="other")),
            replace(TARGET, destination="other"),
        ):
            with self.subTest(scope=scope), self.assertRaises(StateError):
                delta = StateDelta(references=(replace(REFERENCE, scope=scope),))
                apply_terminal(SNAPSHOT, INTENT, SUCCESS, delta)

    def test_intent_requires_committed_reference_and_exact_approval(self) -> None:
        updated = apply_terminal(SNAPSHOT, INTENT, SUCCESS, DELTA)
        action = replace(
            ACTION,
            scope=replace(ACTION_SCOPE, state_version="1"),
            ref=TARGET.ref,
            secret_references=(REFERENCE,),
        )
        approval = _approval(action)
        with self.assertRaises(StateError):
            DispatchIntent.from_action(action, SNAPSHOT, CONTEXT, NOW, approval=approval)
        with self.assertRaises(StateError):
            DispatchIntent.from_action(action, updated, CONTEXT, NOW)
        for altered in (
            replace(approval, action_digest="0" * 64),
            replace(approval, decision=OperatorDecision.DENY),
            replace(approval, call_id="other"),
        ):
            with self.subTest(approval=altered), self.assertRaises(StateError):
                DispatchIntent.from_action(action, updated, CONTEXT, NOW, approval=altered)
        intent = DispatchIntent.from_action(action, updated, CONTEXT, NOW, approval=approval)
        self.assertEqual(intent.action_digest, action.digest())
        self.assertEqual(intent.expected_version, 1)
        self.assertEqual(intent.approver_id, "operator")
        self.assertNotIn(REFERENCE.reference_id, repr(intent))
        rotated = replace(action, secret_references=(replace(REFERENCE, generation=2),))
        with self.assertRaises(StateError):
            DispatchIntent.from_action(rotated, updated, CONTEXT, NOW, approval=_approval(rotated))

    def test_mutation_requires_approval_and_destructive_intent_denied(self) -> None:
        mutation = replace(ACTION, effect=ActionEffect.MUTATION)
        with self.assertRaises(StateError):
            DispatchIntent.from_action(mutation, SNAPSHOT, CONTEXT, NOW)
        intent = DispatchIntent.from_action(
            mutation, SNAPSHOT, CONTEXT, NOW, approval=_approval(mutation)
        )
        self.assertEqual(intent.approver_id, "operator")
        destructive = replace(mutation, effect=ActionEffect.DESTRUCTIVE)
        with self.assertRaises(StateError):
            DispatchIntent.from_action(
                destructive, SNAPSHOT, CONTEXT, NOW, approval=_approval(destructive)
            )

    def test_bounds_and_duplicate_fields(self) -> None:
        for version in (-1, True, MAX_STATE_VERSION + 1):
            with self.subTest(version=version), self.assertRaises(StateError):
                replace(SNAPSHOT, version=version)
        with self.assertRaises(StateError):
            replace(SNAPSHOT, contract_version=2)
        with self.assertRaises(StateError):
            Fact("count", MAX_STATE_VERSION + 1)
        with self.assertRaises(StateError):
            StateDelta((Fact("ready", True), Fact("ready", False)))
        with self.assertRaises(StateError):
            StateDelta(references=(REFERENCE, REFERENCE))
        with self.assertRaises(StateError):
            facts = tuple(Fact(f"field-{index}", index) for index in range(MAX_STATE_FIELDS + 1))
            StateDelta(facts)
        with self.assertRaises(StateError):
            replace(INTENT, created_at=NOW.replace(tzinfo=None))
