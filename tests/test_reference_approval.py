"""Reference-bearing action and approval tests; no credential dispatch."""

import unittest
from dataclasses import replace
from uuid import uuid4

from taklebox.core.approval import ApprovalBook, ApprovalCheck, ApprovalError, OperatorDecision
from taklebox.core.contracts import JsonObject, ToolDescriptor, ToolProposal, ToolRef
from taklebox.core.credentials import SecretScope
from taklebox.core.policy import (
    ActionEffect,
    ActionScope,
    Decision,
    PolicyError,
    PolicyGrant,
    PolicySnapshot,
    Reason,
    registry_digest,
)
from taklebox.core.registry import ToolRegistry
from taklebox.core.secret_store import SecretValue
from taklebox.secret_store import InMemorySecretStore

SCHEMA = JsonObject(
    '{"type":"object","properties":{"q":{"type":"string"},"managed":{"type":"string"},'
    '"optional":{"type":"string"}},"required":["q","managed"]}'
)
REF = ToolRef("alpha", "lookup", SCHEMA.digest())
REGISTRY = ToolRegistry.build((ToolDescriptor(REF, SCHEMA),))
SCOPE = ActionScope(
    "actor", "agent", "run", registry_digest(REGISTRY), "cfg", "pol", "integration", "state"
)
GRANT = PolicyGrant(REF, "target", ActionEffect.READ_ONLY, managed_fields=("managed", "optional"))
POLICY = PolicySnapshot(SCOPE, (GRANT,))
PROPOSAL = ToolProposal("call", REGISTRY.entries[0].alias, JsonObject('{"q":"sample"}'))


class ReferenceApprovalTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = InMemorySecretStore()
        self.value = SecretValue(f"synthetic-{uuid4().hex}")
        self.reference = self.store.put(SecretScope("agent", REF, "target", "managed"), self.value)
        self.optional = self.store.put(SecretScope("agent", REF, "target", "optional"), self.value)
        self.action = POLICY.prepare(REGISTRY, PROPOSAL, "target", "action", store=self.store)
        self.book = ApprovalBook("run", "operator")

    def approve(self) -> None:
        self.book.record_decision(
            self.action,
            POLICY,
            REGISTRY,
            OperatorDecision.APPROVE,
            ttl_seconds=30,
            store=self.store,
        )

    def test_exact_reference_action_and_single_use(self) -> None:
        self.assertEqual(set(self.action.secret_references), {self.reference, self.optional})
        self.assertEqual(self.action.arguments, PROPOSAL.arguments)
        self.assertNotIn(self.value.value, repr(self.action))
        self.assertNotIn(self.reference.reference_id, repr(self.action))
        self.assertEqual(
            POLICY.evaluate(self.action, REGISTRY, store=self.store).decision,
            Decision.APPROVAL_REQUIRED,
        )
        self.assertEqual(POLICY.evaluate(self.action, REGISTRY).reason, Reason.SECRET_BINDING)
        with self.assertRaises(ApprovalError):
            self.book.record_decision(
                self.action, POLICY, REGISTRY, OperatorDecision.APPROVE, ttl_seconds=30
            )
        self.approve()
        reordered = replace(self.action, secret_references=(self.optional, self.reference))
        self.assertEqual(reordered.digest(), self.action.digest())
        self.assertEqual(
            self.book.consume(reordered, POLICY, REGISTRY, store=self.store), ApprovalCheck.APPROVED
        )
        self.assertEqual(
            self.book.consume(self.action, POLICY, REGISTRY, store=self.store),
            ApprovalCheck.ALREADY_USED,
        )

    def test_rotation_and_revocation_invalidate_approval(self) -> None:
        for rotate in (True, False):
            with self.subTest(rotate=rotate):
                self.setUp()
                self.approve()
                if rotate:
                    changed = self.store.rotate(self.reference.scope, self.reference, self.value)
                    updated = POLICY.prepare(
                        REGISTRY, PROPOSAL, "target", "action", store=self.store
                    )
                    self.assertIn(changed, updated.secret_references)
                    self.assertNotEqual(updated.digest(), self.action.digest())
                else:
                    self.store.revoke(self.reference.scope, self.reference)
                    with self.assertRaises(PolicyError):
                        POLICY.prepare(REGISTRY, PROPOSAL, "target", "action", store=self.store)
                self.assertEqual(
                    self.book.consume(self.action, POLICY, REGISTRY, store=self.store),
                    ApprovalCheck.POLICY_DENIED,
                )
                self.assertEqual(
                    self.book.consume(self.action, POLICY, REGISTRY, store=self.store),
                    ApprovalCheck.ALREADY_USED,
                )

    def test_missing_binding_forged_reference_and_managed_arguments_denied(self) -> None:
        with self.assertRaises(PolicyError):
            POLICY.prepare(REGISTRY, PROPOSAL, "target", "action")
        for name in ("managed", "optional"):
            with self.subTest(name=name):
                arguments = JsonObject.from_mapping({"q": "sample", name: "model-supplied"})
                with self.assertRaises(PolicyError):
                    POLICY.prepare(
                        REGISTRY,
                        replace(PROPOSAL, arguments=arguments),
                        "target",
                        "action",
                        store=self.store,
                    )
                altered = replace(self.action, arguments=arguments)
                self.assertEqual(
                    POLICY.evaluate(altered, REGISTRY, store=self.store).reason,
                    Reason.INVALID_ARGUMENTS,
                )
        for references in (
            (),
            (self.reference,),
            (replace(self.reference, reference_id="forged"), self.optional),
            (replace(self.reference, generation=2), self.optional),
        ):
            with self.subTest(references=references):
                forged = replace(self.action, secret_references=references)
                self.assertEqual(
                    POLICY.evaluate(forged, REGISTRY, store=self.store).reason,
                    Reason.SECRET_BINDING,
                )
        with self.assertRaises(PolicyError):
            replace(self.action, secret_references=(self.reference, self.reference))
        with self.assertRaises(PolicyError):
            replace(self.action, destination="other")
        with self.assertRaises(PolicyError):
            replace(GRANT, allow_without_approval=True)

    def test_v1_digest_unchanged_and_managed_grant_cannot_be_downgraded(self) -> None:
        legacy = replace(GRANT, managed_fields=())
        policy = PolicySnapshot(SCOPE, (legacy,))
        proposal = replace(PROPOSAL, arguments=JsonObject('{"q":"sample","managed":"fixture"}'))
        action = policy.prepare(REGISTRY, proposal, "target", "action")
        expected = JsonObject.from_mapping(
            {
                "version": 1,
                "scope": SCOPE.data(),
                "policy_digest": policy.digest(),
                "action": "action",
                "call": "call",
                "ref": {"server": REF.server_id, "tool": REF.name, "schema": REF.schema_digest},
                "destination": "target",
                "arguments": proposal.arguments.to_mapping(),
                "effect": ActionEffect.READ_ONLY.value,
                "secret_binding": {"version": 1, "references": []},
            }
        ).digest()
        self.assertEqual(action.digest(), expected)
        self.assertNotIn("managed_fields", legacy.data())
        self.assertNotEqual(policy.digest(), POLICY.digest())
        self.assertEqual(POLICY.evaluate(action, REGISTRY).reason, Reason.STALE_CONTEXT)
        self.assertEqual(
            policy.evaluate(
                replace(self.action, policy_digest=policy.digest()), REGISTRY, store=self.store
            ).reason,
            Reason.SECRET_BINDING,
        )
        self.assertEqual(
            POLICY.evaluate(
                replace(action, policy_digest=POLICY.digest()), REGISTRY, store=self.store
            ).reason,
            Reason.SECRET_BINDING,
        )

    def test_changed_reference_digest_cannot_consume_prior_decision(self) -> None:
        self.approve()
        self.store.rotate(self.reference.scope, self.reference, self.value)
        new_action = POLICY.prepare(REGISTRY, PROPOSAL, "target", "action", store=self.store)
        result = self.book.consume(new_action, POLICY, REGISTRY, store=self.store)
        self.assertEqual(result, ApprovalCheck.MISMATCH)
        self.assertEqual(
            self.book.consume(self.action, POLICY, REGISTRY, store=self.store),
            ApprovalCheck.ALREADY_USED,
        )

    def test_no_managed_action_without_store_or_current_scope(self) -> None:
        empty = InMemorySecretStore()
        for store in (None, empty):
            with self.subTest(store=store):
                with self.assertRaises(PolicyError):
                    POLICY.prepare(REGISTRY, PROPOSAL, "target", "action", store=store)
                verdict = POLICY.evaluate(self.action, REGISTRY, store=store)
                self.assertEqual(verdict.reason, Reason.SECRET_BINDING)
        with self.assertRaises(PolicyError):
            replace(self.action, scope=replace(SCOPE, agent_id="other"))
