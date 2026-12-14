"""Synthetic approval binding, expiry, replay and freshness tests."""

import unittest
from dataclasses import replace

from taklebox.core.approval import (
    MAX_APPROVAL_RECORDS,
    MAX_APPROVAL_TTL,
    ApprovalBook,
    ApprovalCheck,
    ApprovalError,
    OperatorDecision,
)
from taklebox.core.contracts import JsonObject, ToolDescriptor, ToolProposal, ToolRef
from taklebox.core.policy import (
    ActionEffect,
    ActionScope,
    EffectiveAction,
    PolicyGrant,
    PolicySnapshot,
    registry_digest,
)
from taklebox.core.registry import ToolRegistry

SCHEMA = JsonObject('{"type":"object","properties":{"q":{"type":"string"}},"required":["q"]}')
REF = ToolRef("alpha", "write", SCHEMA.digest())
REGISTRY = ToolRegistry.build((ToolDescriptor(REF, SCHEMA),))
SCOPE = ActionScope(
    "actor", "agent", "run", registry_digest(REGISTRY), "cfg-1", "pol-1", "int-1", "state-1"
)
GRANT = PolicyGrant(REF, "synthetic-alpha", ActionEffect.MUTATION)
POLICY = PolicySnapshot(SCOPE, (GRANT,))
PROPOSAL = ToolProposal("call-1", REGISTRY.entries[0].alias, JsonObject('{"q":"sample"}'))
ACTION = POLICY.prepare(REGISTRY, PROPOSAL, GRANT.destination, "action-1")


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class ApprovalTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = Clock()
        self.book = ApprovalBook("run", "operator", clock=self.clock)

    def approve(self, action: EffectiveAction = ACTION) -> None:
        self.book.record_decision(
            action, POLICY, REGISTRY, OperatorDecision.APPROVE, ttl_seconds=10
        )

    def test_exact_binding_and_single_use(self) -> None:
        self.assertEqual(self.book.consume(ACTION, POLICY, REGISTRY), ApprovalCheck.NO_RECORD)
        record = self.book.record_decision(
            ACTION, POLICY, REGISTRY, OperatorDecision.APPROVE, ttl_seconds=10
        )
        self.assertEqual(record.action_digest, ACTION.digest())
        self.assertEqual(record.approver_id, "operator")
        self.assertEqual(record.run_id, "run")
        self.assertEqual(record.call_id, "call-1")
        self.assertEqual(record.expires_at, 110)
        self.assertNotIn("sample", repr(record))
        equivalent = replace(ACTION, arguments=JsonObject('{ "q" : "sample" }'))
        self.assertEqual(self.book.consume(equivalent, POLICY, REGISTRY), ApprovalCheck.APPROVED)
        self.assertEqual(self.book.consume(ACTION, POLICY, REGISTRY), ApprovalCheck.ALREADY_USED)
        with self.assertRaises(ApprovalError):
            self.approve()
        # A separate book cannot accept a record or digest as authority.
        other = ApprovalBook("run", "operator", clock=self.clock)
        self.assertEqual(other.consume(ACTION, POLICY, REGISTRY), ApprovalCheck.NO_RECORD)

    def test_denial_and_cancellation_are_terminal(self) -> None:
        self.book.record_decision(ACTION, POLICY, REGISTRY, OperatorDecision.DENY, ttl_seconds=10)
        self.assertEqual(self.book.consume(ACTION, POLICY, REGISTRY), ApprovalCheck.DENIED)
        with self.assertRaises(ApprovalError):
            self.approve()
        self.book = ApprovalBook("run", "operator", clock=self.clock)
        self.approve()
        self.assertEqual(
            self.book.consume(ACTION, POLICY, REGISTRY, cancelled=True),
            ApprovalCheck.CANCELLED,
        )
        self.assertEqual(self.book.consume(ACTION, POLICY, REGISTRY), ApprovalCheck.ALREADY_USED)

    def test_expiry_boundary_and_invalid_clocks(self) -> None:
        for time_value, expected in (
            (109.999, ApprovalCheck.APPROVED),
            (110.0, ApprovalCheck.EXPIRED),
            (111.0, ApprovalCheck.EXPIRED),
            (99.0, ApprovalCheck.CLOCK_INVALID),
            (float("nan"), ApprovalCheck.CLOCK_INVALID),
            (float("inf"), ApprovalCheck.CLOCK_INVALID),
        ):
            with self.subTest(time_value=time_value):
                self.clock.now = 100
                self.book = ApprovalBook("run", "operator", clock=self.clock)
                self.approve()
                self.clock.now = time_value
                self.assertEqual(self.book.consume(ACTION, POLICY, REGISTRY), expected)
                self.assertEqual(
                    self.book.consume(ACTION, POLICY, REGISTRY), ApprovalCheck.ALREADY_USED
                )
                if expected == ApprovalCheck.CLOCK_INVALID:
                    self.clock.now = 120
                    with self.assertRaises(ApprovalError):
                        self.approve(replace(ACTION, action_id="action-2", call_id="call-2"))

    def test_edited_action_is_not_approved(self) -> None:
        other_ref = ToolRef("beta", "write", SCHEMA.digest())
        altered_schema = ToolRef("alpha", "write", "0" * 64)
        for altered in (
            replace(ACTION, call_id="call-2"),
            replace(ACTION, ref=other_ref),
            replace(ACTION, ref=altered_schema),
            replace(ACTION, destination="other"),
            replace(ACTION, arguments=JsonObject('{"q":"other"}')),
            replace(ACTION, effect=ActionEffect.READ_ONLY),
            replace(ACTION, policy_digest="0" * 64),
            replace(ACTION, scope=replace(SCOPE, actor_id="other")),
            replace(ACTION, scope=replace(SCOPE, agent_id="other")),
            replace(ACTION, scope=replace(SCOPE, run_id="other")),
            replace(ACTION, scope=replace(SCOPE, config_version="other")),
            replace(ACTION, scope=replace(SCOPE, policy_version="other")),
            replace(ACTION, scope=replace(SCOPE, integration_version="other")),
            replace(ACTION, scope=replace(SCOPE, state_version="other")),
            replace(ACTION, scope=replace(SCOPE, snapshot_digest="0" * 64)),
        ):
            with self.subTest(altered=altered):
                self.book = ApprovalBook("run", "operator", clock=self.clock)
                self.approve()
                self.assertEqual(
                    self.book.consume(altered, POLICY, REGISTRY), ApprovalCheck.MISMATCH
                )
                self.assertEqual(
                    self.book.consume(ACTION, POLICY, REGISTRY), ApprovalCheck.ALREADY_USED
                )
        self.book = ApprovalBook("run", "operator", clock=self.clock)
        self.approve()
        self.assertEqual(
            self.book.consume(replace(ACTION, action_id="other"), POLICY, REGISTRY),
            ApprovalCheck.NO_RECORD,
        )

    def test_policy_and_registry_rechecked_at_consumption(self) -> None:
        for policy, registry in (
            (PolicySnapshot(SCOPE), REGISTRY),
            (PolicySnapshot(replace(SCOPE, state_version="new"), (GRANT,)), REGISTRY),
            (
                POLICY,
                ToolRegistry.build((ToolDescriptor(REF, SCHEMA, description="new"),)),
            ),
        ):
            with self.subTest(policy=policy):
                self.book = ApprovalBook("run", "operator", clock=self.clock)
                self.approve()
                self.assertEqual(
                    self.book.consume(ACTION, policy, registry), ApprovalCheck.POLICY_DENIED
                )
                self.assertEqual(
                    self.book.consume(ACTION, POLICY, REGISTRY), ApprovalCheck.ALREADY_USED
                )

    def test_cannot_approve_policy_denial_or_exempt_read(self) -> None:
        for grant in (
            replace(GRANT, effect=ActionEffect.DESTRUCTIVE),
            replace(GRANT, effect=ActionEffect.READ_ONLY, allow_without_approval=True),
        ):
            policy = PolicySnapshot(SCOPE, (grant,))
            action = policy.prepare(REGISTRY, PROPOSAL, grant.destination, "action-1")
            with self.assertRaises(ApprovalError):
                self.book.record_decision(
                    action, policy, REGISTRY, OperatorDecision.APPROVE, ttl_seconds=10
                )
        with self.assertRaises(ApprovalError):
            self.book.record_decision(
                ACTION, PolicySnapshot(SCOPE), REGISTRY, OperatorDecision.APPROVE, ttl_seconds=10
            )

    def test_bounded_records_and_no_reissue(self) -> None:
        self.book = ApprovalBook("run", "operator", clock=self.clock, max_records=1)
        self.approve()
        self.assertEqual(self.book.consume(ACTION, POLICY, REGISTRY), ApprovalCheck.APPROVED)
        with self.assertRaises(ApprovalError):
            self.approve(replace(ACTION, action_id="action-2", call_id="call-2"))
        self.book = ApprovalBook("run", "operator", clock=self.clock)
        self.approve()
        with self.assertRaises(ApprovalError):
            self.approve(replace(ACTION, action_id="action-2"))
        with self.assertRaises(ApprovalError):
            self.approve(replace(ACTION, call_id="call-2"))

    def test_invalid_lifetimes_and_run_binding(self) -> None:
        for ttl in (0, -1, MAX_APPROVAL_TTL + 1, float("nan"), float("inf"), True):
            with self.subTest(ttl=ttl), self.assertRaises(ApprovalError):
                self.book.record_decision(
                    ACTION, POLICY, REGISTRY, OperatorDecision.APPROVE, ttl_seconds=ttl
                )
        for limit in (0, MAX_APPROVAL_RECORDS + 1, True):
            with self.subTest(limit=limit), self.assertRaises(ApprovalError):
                ApprovalBook("run", "operator", max_records=limit)
        other = ApprovalBook("other", "operator", clock=self.clock)
        with self.assertRaises(ApprovalError):
            other.record_decision(
                ACTION, POLICY, REGISTRY, OperatorDecision.APPROVE, ttl_seconds=10
            )
        self.book.record_decision(
            ACTION, POLICY, REGISTRY, OperatorDecision.APPROVE, ttl_seconds=MAX_APPROVAL_TTL
        )
