"""Composition tests for the single controlled synthetic execution path."""

import asyncio
import unittest
from dataclasses import replace

from taklebox.core.approval import OperatorDecision
from taklebox.core.budget import BudgetLimits, BudgetStop
from taklebox.core.contracts import (
    EvidenceLevel,
    ExecutionStatus,
    InferenceRequest,
    InferenceResult,
    JsonObject,
    TokenUsage,
)
from taklebox.core.engine import (
    FixtureGrant,
    FixtureTarget,
    RunCancelled,
    StopReason,
    fixture_input_bound,
    run_controlled,
)
from taklebox.core.policy import (
    ActionEffect,
    ActionScope,
    EffectiveAction,
    PolicyGrant,
    PolicySnapshot,
    registry_digest,
)

from test_engine import REF, REGISTRY, Provider, Transport, context, proposal

SCOPE = ActionScope(
    "operator",
    "agent",
    "run",
    registry_digest(REGISTRY),
    "config",
    "policy",
    "integration",
    "state",
)


class ControlledTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.transport = Transport()
        self.target = FixtureTarget(
            "alpha", "synthetic", self.transport, (FixtureGrant(REF, ("value",)),)
        )
        self.grant = PolicyGrant(REF, "synthetic", ActionEffect.MUTATION)
        self.policy = PolicySnapshot(SCOPE, (self.grant,))
        self.reviews: list[EffectiveAction] = []

    async def approve(self, action: EffectiveAction) -> OperatorDecision:
        self.reviews.append(action)
        return OperatorDecision.APPROVE

    async def test_approval_required_and_exact_transformed_arguments(self) -> None:
        provider = Provider((proposal(),))
        report = await run_controlled(
            provider,
            self.target,
            lambda: (self.policy, REGISTRY),
            "lookup",
            context(),
            input_bound=fixture_input_bound,
            approve=self.approve,
            prepare_arguments=lambda _: JsonObject('{"query":"prepared"}'),
        )
        self.assertEqual(report.stop, StopReason.COMPLETE)
        self.assertEqual(self.transport.calls, [REF])
        self.assertEqual(len(self.reviews), 1)
        self.assertEqual(self.reviews[0].arguments, JsonObject('{"query":"prepared"}'))
        self.assertEqual(report.outcomes[0].evidence, EvidenceLevel.PROTOCOL)
        self.assertIsNone(report.outcomes[0].state_changed)
        self.assertNotIn("synthetic-canary", provider.requests[1].messages[-1].text)
        assert report.budget is not None
        self.assertEqual(report.budget.proposals, 1)
        self.assertEqual(report.budget.turns, 2)
        self.assertGreater(report.budget.reserved_tokens, 2048)

    async def test_missing_denied_or_destructive_approval_never_dispatches(self) -> None:
        async def deny(action: EffectiveAction) -> OperatorDecision:
            self.reviews.append(action)
            return OperatorDecision.DENY

        for effect, approver in (
            (ActionEffect.MUTATION, None),
            (ActionEffect.PUBLIC_WRITE, deny),
            (ActionEffect.UNKNOWN, deny),
            (ActionEffect.DESTRUCTIVE, self.approve),
        ):
            with self.subTest(effect=effect):
                self.policy = PolicySnapshot(SCOPE, (replace(self.grant, effect=effect),))
                report = await run_controlled(
                    Provider((proposal(),)),
                    self.target,
                    lambda: (self.policy, REGISTRY),
                    "lookup",
                    context(),
                    input_bound=fixture_input_bound,
                    approve=approver,
                )
                self.assertEqual(report.stop, StopReason.DENIED)
                self.assertEqual(report.dispatched, 0)
                self.assertEqual(self.transport.calls, [])
        self.assertEqual(len(self.reviews), 2)

    async def test_invalid_effective_arguments_prevent_review_and_dispatch(self) -> None:
        report = await run_controlled(
            Provider((proposal(),)),
            self.target,
            lambda: (self.policy, REGISTRY),
            "lookup",
            context(),
            input_bound=fixture_input_bound,
            approve=self.approve,
            prepare_arguments=lambda _: JsonObject('{"query":false}'),
        )
        self.assertEqual(report.stop, StopReason.INVALID)
        self.assertEqual(self.reviews, [])
        self.assertEqual(self.transport.calls, [])

    async def test_stale_policy_after_operator_approval(self) -> None:
        async def change(action: EffectiveAction) -> OperatorDecision:
            self.reviews.append(action)
            self.policy = PolicySnapshot(replace(SCOPE, state_version="changed"), (self.grant,))
            return OperatorDecision.APPROVE

        report = await run_controlled(
            Provider((proposal(),)),
            self.target,
            lambda: (self.policy, REGISTRY),
            "lookup",
            context(),
            input_bound=fixture_input_bound,
            approve=change,
        )
        self.assertEqual(report.stop, StopReason.DENIED)
        self.assertEqual(report.dispatched, 0)
        self.assertEqual(len(self.reviews), 1)
        self.assertEqual(self.transport.calls, [])

    async def test_destination_mismatch_prevents_projection_and_dispatch(self) -> None:
        self.policy = PolicySnapshot(SCOPE, (replace(self.grant, destination="different"),))
        provider = Provider((proposal(),))
        report = await run_controlled(
            provider,
            self.target,
            lambda: (self.policy, REGISTRY),
            "lookup",
            context(),
            input_bound=fixture_input_bound,
            approve=self.approve,
        )
        self.assertEqual(provider.requests[0].tools, ())
        self.assertEqual(report.stop, StopReason.DENIED)
        self.assertEqual(self.reviews, [])
        self.assertEqual(self.transport.calls, [])

    async def test_budget_stops_before_generation_or_dispatch(self) -> None:
        for limits, bound, reason in (
            (BudgetLimits(), None, BudgetStop.TOKEN_BOUND),
            (BudgetLimits(max_total_tokens=1024), fixture_input_bound(1000), BudgetStop.TOKENS),
            (BudgetLimits(max_dispatches=0), 1000, BudgetStop.DISPATCHES),
        ):
            with self.subTest(reason=reason):
                provider = Provider((proposal(),))
                report = await run_controlled(
                    provider,
                    self.target,
                    lambda: (self.policy, REGISTRY),
                    "lookup",
                    context(),
                    limits,
                    input_bound=lambda _: bound,
                    approve=self.approve,
                )
                self.assertEqual(report.stop, StopReason.LIMIT)
                assert report.budget is not None
                self.assertEqual(report.budget.stop, reason)
                self.assertEqual(self.transport.calls, [])
                self.assertEqual(self.reviews, [])

    async def test_invalid_provider_usage_blocks_dispatch(self) -> None:
        class BadUsage(Provider):
            async def generate(self, request: InferenceRequest) -> InferenceResult:
                result = await super().generate(request)
                return replace(result, usage=TokenUsage(1000000, 0))

        report = await run_controlled(
            BadUsage((proposal(),)),
            self.target,
            lambda: (self.policy, REGISTRY),
            "lookup",
            context(),
            input_bound=fixture_input_bound,
            approve=self.approve,
        )
        self.assertEqual(report.stop, StopReason.LIMIT)
        assert report.budget is not None
        self.assertEqual(report.budget.stop, BudgetStop.INVALID_USAGE)
        self.assertEqual(self.transport.calls, [])

    async def test_operator_timeout_and_cancellation_do_not_dispatch(self) -> None:
        async def slow(action: EffectiveAction) -> OperatorDecision:
            self.reviews.append(action)
            await asyncio.sleep(10)
            return OperatorDecision.APPROVE

        report = await run_controlled(
            Provider((proposal(),)),
            self.target,
            lambda: (self.policy, REGISTRY),
            "lookup",
            context(),
            BudgetLimits(request_timeout=0.05),
            input_bound=fixture_input_bound,
            approve=slow,
        )
        self.assertEqual(report.stop, StopReason.TIMEOUT)
        self.assertEqual(self.transport.calls, [])
        self.reviews.clear()
        task = asyncio.create_task(
            run_controlled(
                Provider((proposal(),)),
                self.target,
                lambda: (self.policy, REGISTRY),
                "lookup",
                context(),
                input_bound=fixture_input_bound,
                approve=slow,
            )
        )
        async with asyncio.timeout(1):
            while not self.reviews:
                await asyncio.sleep(0.001)
        task.cancel()
        with self.assertRaises(RunCancelled) as error:
            await task
        self.assertEqual(error.exception.report.dispatched, 0)
        self.assertEqual(self.transport.calls, [])

    async def test_inflight_cancellation_reports_unknown_and_propagates(self) -> None:
        self.transport.mode = "timeout"
        task = asyncio.create_task(
            run_controlled(
                Provider((proposal(),)),
                self.target,
                lambda: (self.policy, REGISTRY),
                "lookup",
                context(),
                input_bound=fixture_input_bound,
                approve=self.approve,
            )
        )
        async with asyncio.timeout(1):
            while not self.transport.calls:
                await asyncio.sleep(0.001)
        task.cancel()
        with self.assertRaises(RunCancelled) as error:
            await task
        report = error.exception.report
        self.assertEqual(report.stop, StopReason.CANCELLED)
        self.assertEqual(report.dispatched, 1)
        self.assertEqual(report.outcomes[0].status, ExecutionStatus.UNKNOWN)
        self.assertIsNone(report.outcomes[0].state_changed)
        self.assertEqual(self.transport.calls, [REF])
