"""Composed ledger execution through the existing controlled fixture path."""

import asyncio
import json
import tempfile
import unittest
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from taklebox.backup import backup_database, restore_database
from taklebox.core.approval import OperatorDecision
from taklebox.core.budget import BudgetLimits, BudgetStop
from taklebox.core.contracts import (
    EvidenceLevel,
    ExecutionStatus,
    FinishReason,
    InferenceRequest,
    InferenceResult,
    JsonObject,
    Message,
    OperationContext,
    ProviderCapabilities,
    ProviderInputAccounting,
    RawToolResult,
    Role,
    TokenUsage,
    ToolDescriptor,
    ToolProposal,
    ToolRef,
)
from taklebox.core.engine import (
    FixtureTarget,
    RunCancelled,
    RunReport,
    StopReason,
    _context_size,
    fixture_input_bound,
    run_controlled,
)
from taklebox.core.ledger import EventKind, EventReason
from taklebox.core.ledger_run import LedgerCoverage
from taklebox.core.policy import (
    ActionEffect,
    ActionScope,
    EffectiveAction,
    PolicyGrant,
    PolicySnapshot,
    registry_digest,
)
from taklebox.core.registry import ToolRegistry
from taklebox.core.state import StateError, StateScope
from taklebox.replay import replay_export
from taklebox.sqlite_state import SQLiteStateStore

SCHEMA = JsonObject('{"type":"object","properties":{},"additionalProperties":false}')
REF = ToolRef("fixture", "read", SCHEMA.digest())
REGISTRY = ToolRegistry.build((ToolDescriptor(REF, SCHEMA),))
ALIAS = REGISTRY.entries[0].alias
SCOPE = StateScope("agent", "fixture", "target")
PROPOSAL = ToolProposal("untrusted-call-canary", ALIAS, JsonObject())
_DEFAULT_LIMITS = BudgetLimits()


class Provider:
    def __init__(self, proposals: tuple[ToolProposal, ...] = (PROPOSAL,)) -> None:
        self.proposals = proposals
        self.requests: list[InferenceRequest] = []
        self.accounted: list[InferenceRequest] = []
        self.window = 1048576

    async def capabilities(self, context: OperationContext) -> ProviderCapabilities:
        return ProviderCapabilities(True)

    @staticmethod
    def bound(request: InferenceRequest) -> int:
        # Synthetic serializer and fixed framing; never assume this for a real provider.
        size = _context_size(list(request.messages), request.tools) + len(request.options.text)
        return fixture_input_bound(size)

    async def account_input(self, request: InferenceRequest) -> ProviderInputAccounting | None:
        self.accounted.append(request)
        return ProviderInputAccounting(True, self.window, self.bound(request))

    async def generate(self, request: InferenceRequest) -> InferenceResult:
        self.requests.append(request)
        if len(self.requests) == 1 and self.proposals:
            return InferenceResult(
                request.context,
                FinishReason.TOOL_CALLS,
                proposals=self.proposals,
            )
        return InferenceResult(request.context, FinishReason.STOP, "untrusted-text-canary")


class PreparedProvider(Provider):
    """One-shot synthetic preparation oracle, not a real provider or server proof."""

    def __init__(self) -> None:
        super().__init__()
        self.clock: Callable[[], float] = asyncio.get_running_loop().time
        self.ready: InferenceRequest | None = None
        self.closed = False
        self.busy = False
        self.discarded = 0
        self.sends = 0
        self.evaluations = 0

    def discard(self) -> None:
        if self.ready is not None:
            self.discarded += 1
        self.ready = None

    def close(self) -> None:
        self.closed = True
        self.discard()

    async def account_input(self, request: InferenceRequest) -> ProviderInputAccounting | None:
        if self.closed or self.busy:
            raise RuntimeError("fixture preparation unavailable")
        self.discard()
        if self.clock() >= request.context.deadline:
            raise TimeoutError
        evidence = await super().account_input(request)
        self.ready = request
        return evidence

    async def generate(self, request: InferenceRequest) -> InferenceResult:
        if (
            self.closed
            or self.busy
            or self.ready is not request
            or self.clock() >= request.context.deadline
        ):
            self.discard()
            raise RuntimeError("fixture admission refused")
        # Consume before the first suspension; failures cannot restore admission.
        self.ready = None
        self.busy = True
        self.sends += 1
        try:
            await asyncio.sleep(0)
            self.evaluations += 1
            return await super().generate(request)
        finally:
            self.busy = False


class Transport:
    def __init__(self, mode: str = "success") -> None:
        self.mode = mode
        self.calls = 0

    async def connect(self, context: OperationContext) -> None:
        pass

    async def discover(self, context: OperationContext) -> tuple[ToolDescriptor, ...]:
        return (REGISTRY.entries[0].descriptor,)

    async def close(self, context: OperationContext) -> None:
        pass

    async def call(
        self,
        tool: ToolRef,
        arguments: JsonObject,
        context: OperationContext,
    ) -> RawToolResult:
        self.calls += 1
        if self.mode == "cancel":
            raise asyncio.CancelledError
        if self.mode == "failure":
            raise RuntimeError("untrusted-error-canary")
        return RawToolResult(context, False, structured=JsonObject('{"value":"result-canary"}'))


class LedgerExecutorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "ledger.sqlite3"
        self.store = SQLiteStateStore(self.path)
        self.addCleanup(self.store.close)

    async def _run(
        self,
        provider: Provider,
        transport: Transport,
        *,
        require_approval: bool = False,
        decision: OperatorDecision = OperatorDecision.APPROVE,
        limits: BudgetLimits = _DEFAULT_LIMITS,
    ) -> RunReport:
        scope = ActionScope(
            "operator",
            SCOPE.agent_id,
            "run",
            registry_digest(REGISTRY),
            "cfg",
            "pol",
            "int",
            str(self.store.load(SCOPE).version),
        )
        self.registry = REGISTRY
        self.policy = PolicySnapshot(
            scope,
            (PolicyGrant(REF, SCOPE.destination, ActionEffect.READ_ONLY, not require_approval),),
        )

        async def approve(action: EffectiveAction) -> OperatorDecision:
            return decision

        return await run_controlled(
            provider,
            FixtureTarget(SCOPE.server_id, SCOPE.destination, transport),
            lambda: (self.policy, self.registry),
            "untrusted-objective-canary",
            OperationContext("run", "fixture", asyncio.get_running_loop().time() + 5),
            limits,
            input_bound=fixture_input_bound,
            approve=approve,
            ledger_store=self.store,
        )

    async def test_success_approval_and_sanitized_ledger(self) -> None:
        provider = Provider()
        transport = Transport()
        report = await self._run(provider, transport, require_approval=True)
        self.assertEqual(report.stop, StopReason.COMPLETE)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(transport.calls, 1)
        self.assertEqual(report.outcomes[0].evidence, EvidenceLevel.PROTOCOL)
        self.assertEqual(len(provider.requests), 2)
        self.assertEqual(len(provider.accounted), 2)
        for request, accounted in zip(provider.requests, provider.accounted, strict=True):
            self.assertIs(request, accounted)
        history = self.store.query_ledger_events(SCOPE, "run")
        self.assertEqual(
            tuple(event.kind for event in history),
            (
                EventKind.RUN_STARTED,
                EventKind.PROPOSED,
                EventKind.VALIDATED,
                EventKind.APPROVAL_REQUIRED,
                EventKind.APPROVAL_GRANTED,
                EventKind.APPROVAL_CONSUMED,
                EventKind.DISPATCH_INTENT,
                EventKind.INVOCATION_OBSERVED,
                EventKind.RESULT_CLASSIFIED,
                EventKind.COMMITTED,
                EventKind.RUN_STOPPED,
            ),
        )
        self.assertEqual(history[5].source_sequence, history[4].sequence)
        self.assertEqual(history[-1].reason, EventReason.COMPLETE)
        self.assertEqual(history[6].correlation_id, "call:1")
        self.assertEqual(provider.requests[-1].messages[-1].tool_call_id, PROPOSAL.call_id)
        self.assertNotIn(b"canary", self.path.read_bytes())
        self.assertEqual(self.store.unresolved(SCOPE), ())

    async def test_unknown_alias_refused(self) -> None:
        provider = Provider((ToolProposal("remote-id", "unknown", JsonObject()),))
        transport = Transport()
        report = await self._run(provider, transport)
        self.assertEqual(report.stop, StopReason.DENIED)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(transport.calls, 0)
        events = self.store.query_ledger_events(SCOPE, "run")
        self.assertEqual(events[-2].kind, EventKind.REFUSED)
        self.assertEqual(events[-2].reason, EventReason.UNKNOWN_TOOL)
        self.assertIsNone(events[-2].binding)

    async def test_denied_approval_never_dispatches(self) -> None:
        transport = Transport()
        report = await self._run(
            Provider(),
            transport,
            require_approval=True,
            decision=OperatorDecision.DENY,
        )
        self.assertEqual(report.stop, StopReason.DENIED)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(transport.calls, 0)
        events = self.store.query_ledger_events(SCOPE, "run")
        self.assertEqual(events[-2].kind, EventKind.APPROVAL_DENIED)
        self.assertIsNotNone(events[-2].reviewer_id)
        audit = json.loads(replay_export(self.store.export_ledger_run(SCOPE, "run")).report)
        self.assertEqual(audit["attempted"], 1)
        self.assertEqual(audit["refused"], 1)
        self.assertEqual(audit["approved"], 0)
        self.assertTrue(audit["events"][-2]["reviewer_recorded"])

    async def test_batch_refusal_is_bounded(self) -> None:
        provider = Provider((PROPOSAL, ToolProposal("second", ALIAS, JsonObject())))
        transport = Transport()
        report = await self._run(provider, transport)
        self.assertEqual(report.stop, StopReason.LIMIT)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(transport.calls, 0)
        events = self.store.query_ledger_events(SCOPE, "run")
        self.assertEqual(events[1].kind, EventKind.BATCH_REFUSED)
        self.assertEqual(events[1].batch_count, 2)
        audit = json.loads(replay_export(self.store.export_ledger_run(SCOPE, "run")).report)
        self.assertEqual(audit["attempted"], 2)
        self.assertEqual(audit["refused"], 2)
        self.assertEqual(audit["batch_summary_only_refusals"], 0)
        self.assertEqual(audit["observed_local_invocations"], 0)
        self.assertEqual(
            tuple(event.kind for event in events[2:]),
            (
                EventKind.PROPOSED,
                EventKind.REFUSED,
                EventKind.PROPOSED,
                EventKind.REFUSED,
                EventKind.RUN_STOPPED,
            ),
        )

    async def test_oversized_batch_retains_count_without_enumeration(self) -> None:
        proposals = tuple(ToolProposal(f"remote-{i}", ALIAS, JsonObject()) for i in range(33))
        transport = Transport()
        report = await self._run(Provider(proposals), transport)
        self.assertEqual(report.stop, StopReason.LIMIT)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(transport.calls, 0)
        events = self.store.query_ledger_events(SCOPE, "run")
        self.assertEqual(len(events), 3)
        self.assertEqual(events[1].kind, EventKind.BATCH_REFUSED)
        self.assertEqual(events[1].batch_count, 33)
        audit = json.loads(replay_export(self.store.export_ledger_run(SCOPE, "run")).report)
        self.assertEqual(audit["attempted"], 33)
        self.assertEqual(audit["refused"], 33)
        self.assertEqual(audit["batch_summary_only_refusals"], 33)
        self.assertEqual(audit["observed_local_invocations"], 0)

    async def test_admission_failure_never_generates(self) -> None:
        provider = Provider()
        transport = Transport()
        with patch.object(self.store, "start_ledger_run", side_effect=StateError("fixture")):
            report = await self._run(provider, transport)
        self.assertEqual(report.stop, StopReason.DENIED)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.INCOMPLETE)
        self.assertEqual(provider.requests, [])
        self.assertEqual(transport.calls, 0)

    async def test_intent_failure_never_invokes(self) -> None:
        transport = Transport()
        with patch.object(self.store, "begin_ledger", side_effect=StateError("fixture")):
            report = await self._run(Provider(), transport)
        self.assertEqual(report.stop, StopReason.DENIED)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.INCOMPLETE)
        self.assertEqual(transport.calls, 0)

    async def test_commit_failure_leaves_pending_and_never_publishes_result(self) -> None:
        provider = Provider()
        transport = Transport()
        with patch.object(self.store, "commit_ledger", side_effect=StateError("fixture")):
            report = await self._run(provider, transport)
        self.assertEqual(report.stop, StopReason.UNCERTAIN)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.INCOMPLETE)
        self.assertEqual(report.outcomes[0].status, ExecutionStatus.UNKNOWN)
        self.assertEqual(transport.calls, 1)
        self.assertEqual(len(provider.requests), 1)
        self.assertEqual(len(self.store.unresolved(SCOPE)), 1)
        events = self.store.query_ledger_events(SCOPE, "run")
        self.assertEqual(events[-1].kind, EventKind.DISPATCH_INTENT)

    async def test_cancellation_retains_unknown_and_propagates(self) -> None:
        transport = Transport("cancel")
        with self.assertRaises(RunCancelled) as caught:
            await self._run(Provider(), transport)
        self.assertEqual(caught.exception.report.stop, StopReason.CANCELLED)
        self.assertEqual(caught.exception.report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(len(self.store.unresolved(SCOPE)), 1)
        events = self.store.query_ledger_events(SCOPE, "run")
        self.assertEqual(events[-2].kind, EventKind.COMMITTED)
        self.assertEqual(events[-1].reason, EventReason.UNCERTAIN)

    async def test_provider_failure_recorded_without_payload(self) -> None:
        class BrokenProvider(Provider):
            async def generate(self, request: InferenceRequest) -> InferenceResult:
                raise RuntimeError("provider-diagnostic-canary")

        transport = Transport()
        report = await self._run(BrokenProvider(), transport)
        self.assertEqual(report.stop, StopReason.PROVIDER)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(transport.calls, 0)
        events = self.store.query_ledger_events(SCOPE, "run")
        self.assertEqual(events[-2].kind, EventKind.PROVIDER_FAILED)
        self.assertEqual(events[-2].reason, EventReason.PROVIDER)
        self.assertNotIn(b"canary", self.path.read_bytes())

    async def test_invalid_provider_usage_prevents_dispatch(self) -> None:
        class BadUsage(Provider):
            async def generate(self, request: InferenceRequest) -> InferenceResult:
                result = await super().generate(request)
                return InferenceResult(
                    result.context,
                    result.finish,
                    proposals=result.proposals,
                    usage=TokenUsage(1000000, 0),
                )

        transport = Transport()
        report = await self._run(BadUsage(), transport)
        self.assertEqual(report.stop, StopReason.LIMIT)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(transport.calls, 0)
        events = self.store.query_ledger_events(SCOPE, "run")
        self.assertEqual(events[-2].kind, EventKind.PROVIDER_FAILED)

    async def test_duplicate_provider_id_refused_before_second_dispatch(self) -> None:
        class DuplicateProvider(Provider):
            async def generate(self, request: InferenceRequest) -> InferenceResult:
                self.requests.append(request)
                return InferenceResult(
                    request.context,
                    FinishReason.TOOL_CALLS,
                    proposals=(PROPOSAL,),
                )

        transport = Transport()
        report = await self._run(DuplicateProvider(), transport)
        self.assertEqual(report.stop, StopReason.INVALID)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(transport.calls, 1)
        events = self.store.query_ledger_events(SCOPE, "run")
        self.assertEqual(events[-2].kind, EventKind.REFUSED)
        self.assertEqual(events[-2].reason, EventReason.DUPLICATE)
        self.assertNotIn(b"canary", self.path.read_bytes())

    async def test_missing_accounting_never_generates(self) -> None:
        class UnsupportedProvider(Provider):
            async def account_input(self, request: InferenceRequest) -> None:
                return None

        provider = UnsupportedProvider()
        transport = Transport()
        report = await self._run(provider, transport)
        self.assertEqual(report.stop, StopReason.PROVIDER)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(provider.requests, [])
        self.assertEqual(transport.calls, 0)

    async def test_mandatory_overflow_never_generates(self) -> None:
        provider = Provider()
        provider.window = 1
        transport = Transport()
        report = await self._run(provider, transport)
        self.assertEqual(report.stop, StopReason.LIMIT)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(provider.requests, [])
        self.assertEqual(transport.calls, 0)

    async def test_byte_overflow_precedes_accounting(self) -> None:
        provider = Provider()
        transport = Transport()
        report = await self._run(
            provider,
            transport,
            limits=BudgetLimits(max_context_bytes=1),
        )
        self.assertEqual(report.stop, StopReason.LIMIT)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(provider.accounted, [])
        self.assertEqual(provider.requests, [])
        self.assertEqual(transport.calls, 0)

    async def test_token_window_repacking_retains_latest_complete_pair(self) -> None:
        await self._assert_omission_case(duplicate=False)

    async def test_evicted_call_identity_cannot_be_dispatched_again(self) -> None:
        await self._assert_omission_case(duplicate=True)

    async def _assert_omission_case(self, *, duplicate: bool) -> None:
        second = ToolProposal("next", ALIAS, JsonObject())

        class NarrowProvider(Provider):
            async def account_input(
                self, request: InferenceRequest
            ) -> ProviderInputAccounting | None:
                if len(self.requests) == 1:
                    self.window = self.bound(request) + request.token_budget
                return await super().account_input(request)

            async def generate(self, request: InferenceRequest) -> InferenceResult:
                await asyncio.sleep(0.01)
                result = await super().generate(request)
                if len(self.requests) == 2:
                    return InferenceResult(
                        request.context,
                        FinishReason.TOOL_CALLS,
                        proposals=(second,),
                    )
                if duplicate and len(self.requests) == 3:
                    return InferenceResult(
                        request.context,
                        FinishReason.TOOL_CALLS,
                        proposals=(PROPOSAL,),
                    )
                return result

        provider = NarrowProvider()
        transport = Transport()
        limits = BudgetLimits(max_output_tokens=64, min_dispatch_interval=0.001)
        report = await self._run(provider, transport, limits=limits)
        expected = StopReason.INVALID if duplicate else StopReason.COMPLETE
        self.assertEqual(report.stop, expected)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(transport.calls, 2)
        self.assertEqual(report.omitted_context_sources, (1,))
        self.assertEqual(len(provider.requests), 3)
        self.assertGreater(len(provider.accounted), len(provider.requests))
        self.assertIs(provider.requests[-1], provider.accounted[-1])
        self.assertEqual(provider.requests[-1].messages[-1].tool_call_id, second.call_id)
        self.assertEqual(len(provider.requests[-1].messages), 4)
        for request in provider.requests:
            self.assertLessEqual(provider.bound(request) + request.token_budget, provider.window)
        assert report.budget is not None
        self.assertEqual(
            report.budget.reserved_input_tokens,
            sum(provider.bound(request) for request in provider.requests),
        )
        self.assertEqual(report.budget.reserved_output_tokens, 3 * 64)
        history = self.store.query_ledger_events(SCOPE, "run")
        if duplicate:
            self.assertEqual(history[-2].kind, EventKind.REFUSED)
            self.assertEqual(history[-2].reason, EventReason.DUPLICATE)
        encoded = self.store.export_ledger_run(SCOPE, "run")
        replay = replay_export(encoded)
        self.assertEqual(replay.evidence.events, history)
        self.assertEqual(replay.snapshot, self.store.load(SCOPE))
        audit = json.loads(replay.report)
        self.assertEqual(audit["attempted"], 3 if duplicate else 2)
        self.assertEqual(audit["observed_local_invocations"], 2)
        self.assertEqual(audit["committed"], 2)
        self.assertEqual(audit["refused"], int(duplicate))
        self.store.close()
        original = self.path.read_bytes()
        backup = self.path.with_name("omission-backup.sqlite3")
        restored = self.path.with_name("omission-restored.sqlite3")
        manifest = backup_database(self.path, backup)
        backup_bytes = backup.read_bytes()
        restore_database(backup, restored, manifest)
        self.store = SQLiteStateStore(restored)
        self.addCleanup(self.store.close)
        self.assertEqual(self.store.export_ledger_run(SCOPE, "run"), encoded)
        self.assertEqual(replay_export(encoded).report, replay.report)
        self.assertEqual(self.store.query_ledger_events(SCOPE, "run"), history)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(backup.read_bytes(), backup_bytes)
        for surface in (original, backup_bytes, restored.read_bytes(), encoded.encode()):
            self.assertFalse(b"canary" in surface, "untrusted content in durable evidence")

    async def test_cumulative_budget_does_not_refund(self) -> None:
        provider = Provider()
        transport = Transport()
        limits = BudgetLimits(max_total_tokens=1000, max_output_tokens=64)
        report = await self._run(provider, transport, limits=limits)
        self.assertEqual(report.stop, StopReason.LIMIT)
        self.assertEqual(len(provider.requests), 1)
        self.assertEqual(transport.calls, 1)
        assert report.budget is not None
        self.assertEqual(report.budget.stop, BudgetStop.TOKENS)
        self.assertEqual(report.budget.reserved_input_tokens, provider.bound(provider.requests[0]))

    async def test_policy_changed_during_accounting_never_generates(self) -> None:
        provider = Provider()
        original_account = provider.account_input

        async def change(request: InferenceRequest) -> ProviderInputAccounting | None:
            self.policy = replace(self.policy, grants=())
            return await original_account(request)

        transport = Transport()
        with patch.object(provider, "account_input", side_effect=change):
            report = await self._run(provider, transport)
        self.assertEqual(report.stop, StopReason.DENIED)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(provider.requests, [])
        self.assertEqual(transport.calls, 0)

    async def test_schema_changed_after_accounting_blocks_stale_request(self) -> None:
        provider = Provider()
        original_account = provider.account_input
        schema = JsonObject(
            '{"type":"object","properties":{"query":{"type":"string"}},'
            '"required":["query"],"additionalProperties":false}'
        )
        ref = replace(REF, schema_digest=schema.digest())
        registry = ToolRegistry.build((ToolDescriptor(ref, schema),))

        async def change(request: InferenceRequest) -> ProviderInputAccounting | None:
            evidence = await original_account(request)
            if provider.requests:
                self.registry = registry
                self.policy = replace(
                    self.policy,
                    scope=replace(self.policy.scope, snapshot_digest=registry_digest(registry)),
                    grants=(PolicyGrant(ref, SCOPE.destination, ActionEffect.READ_ONLY, True),),
                )
            return evidence

        transport = Transport()
        with patch.object(provider, "account_input", side_effect=change):
            report = await self._run(provider, transport)
        self.assertEqual(report.stop, StopReason.DENIED)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(len(provider.requests), 1)
        self.assertEqual(len(provider.accounted), 2)
        self.assertIs(provider.requests[0], provider.accounted[0])
        self.assertEqual(provider.accounted[1].tools[0].ref, REF)
        self.assertEqual(self.registry.entries[0].descriptor.ref, ref)
        self.assertEqual(transport.calls, 1)
        events = self.store.query_ledger_events(SCOPE, "run")
        self.assertEqual(events[-1].reason, EventReason.STALE)
        audit = json.loads(replay_export(self.store.export_ledger_run(SCOPE, "run")).report)
        self.assertEqual(audit["observed_local_invocations"], 1)
        self.assertEqual(audit["committed"], 1)

    async def test_multibyte_call_identity_overflow_never_dispatches(self) -> None:
        provider = Provider((replace(PROPOSAL, call_id="é" * 513),))
        transport = Transport()
        report = await self._run(provider, transport)
        self.assertEqual(report.stop, StopReason.INVALID)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(transport.calls, 0)
        encoded = self.store.export_ledger_run(SCOPE, "run")
        audit = json.loads(replay_export(encoded).report)
        self.assertEqual(audit["attempted"], 1)
        self.assertEqual(audit["refused"], 1)
        self.assertEqual(audit["dispatch_intents"], 0)
        self.assertEqual(audit["observed_local_invocations"], 0)

    async def test_cancellation_during_accounting_never_generates(self) -> None:
        entered = asyncio.Event()

        class SlowProvider(Provider):
            async def account_input(
                self, request: InferenceRequest
            ) -> ProviderInputAccounting | None:
                entered.set()
                await asyncio.sleep(10)
                return await super().account_input(request)

        provider = SlowProvider()
        transport = Transport()
        task = asyncio.create_task(self._run(provider, transport))
        await asyncio.wait_for(entered.wait(), 1)
        task.cancel()
        with self.assertRaises(RunCancelled) as caught:
            await task
        self.assertEqual(caught.exception.report.stop, StopReason.CANCELLED)
        self.assertEqual(provider.requests, [])
        self.assertEqual(transport.calls, 0)

    async def _run_prepared(
        self,
        provider: PreparedProvider,
        transport: Transport,
        *,
        limits: BudgetLimits = _DEFAULT_LIMITS,
    ) -> RunReport:
        try:
            return await self._run(provider, transport, limits=limits)
        finally:
            provider.close()

    async def test_prepared_exact_request_consumed_once_in_ledger(self) -> None:
        provider = PreparedProvider()
        transport = Transport()
        report = await self._run_prepared(provider, transport)
        self.assertEqual(report.stop, StopReason.COMPLETE)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(provider.sends, 2)
        self.assertEqual(provider.evaluations, 2)
        self.assertEqual(transport.calls, 1)
        self.assertEqual(provider.discarded, 0)
        self.assertTrue(provider.closed)
        self.assertIsNone(provider.ready)
        for sent, counted in zip(provider.requests, provider.accounted, strict=True):
            self.assertIs(sent, counted)
        replay = replay_export(self.store.export_ledger_run(SCOPE, "run"))
        self.assertEqual(replay.snapshot, self.store.load(SCOPE))
        self.assertNotIn("canary", replay.report)
        with self.assertRaises(RuntimeError):
            await provider.generate(provider.requests[-1])
        self.assertEqual(provider.sends, 2)

    async def test_prepared_stale_policy_disposes_without_send(self) -> None:
        provider = PreparedProvider()
        transport = Transport()
        account = provider.account_input

        async def change(request: InferenceRequest) -> ProviderInputAccounting | None:
            evidence = await account(request)
            self.policy = replace(self.policy, grants=())
            return evidence

        with patch.object(provider, "account_input", side_effect=change):
            report = await self._run_prepared(provider, transport)
        self.assertEqual(report.stop, StopReason.DENIED)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(provider.sends, 0)
        self.assertEqual(provider.evaluations, 0)
        self.assertEqual(transport.calls, 0)
        self.assertEqual(provider.discarded, 1)
        self.assertIsNone(provider.ready)
        self.assertTrue(provider.closed)
        history = self.store.query_ledger_events(SCOPE, "run")
        self.assertEqual(history[-1].reason, EventReason.STALE)

    async def test_prepared_cumulative_limit_disposes_second_admission(self) -> None:
        provider = PreparedProvider()
        transport = Transport()
        limits = BudgetLimits(max_total_tokens=1000, max_output_tokens=64)
        report = await self._run_prepared(provider, transport, limits=limits)
        self.assertEqual(report.stop, StopReason.LIMIT)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(provider.sends, 1)
        self.assertEqual(provider.evaluations, 1)
        self.assertEqual(transport.calls, 1)
        self.assertEqual(len(provider.accounted), 2)
        self.assertEqual(provider.discarded, 1)
        self.assertTrue(provider.closed)
        self.assertIsNone(provider.ready)
        assert report.budget is not None
        self.assertEqual(report.budget.stop, BudgetStop.TOKENS)
        self.assertEqual(report.budget.reserved_input_tokens, provider.bound(provider.requests[0]))

    async def test_prepared_replacement_expiry_and_competing_consumers(self) -> None:
        provider = PreparedProvider()
        original = InferenceRequest(
            OperationContext("run", "turn", asyncio.get_running_loop().time() + 5),
            (
                Message(Role.USER, "fixture"),
                Message(Role.ASSISTANT, proposals=(PROPOSAL,)),
                Message(Role.TOOL, "result", tool_call_id=PROPOSAL.call_id),
            ),
            token_budget=64,
        )
        changed = replace(
            original,
            messages=(
                original.messages[0],
                Message(Role.ASSISTANT, proposals=(replace(PROPOSAL, call_id="changed"),)),
                Message(Role.TOOL, "result", tool_call_id="changed"),
            ),
        )
        try:
            await provider.account_input(original)
            await provider.account_input(changed)
            self.assertEqual(provider.discarded, 1)
            with self.assertRaises(RuntimeError):
                await provider.generate(original)
            self.assertEqual(provider.sends, 0)
            await provider.account_input(original)
            with self.assertRaises(RuntimeError):
                await provider.generate(replace(original))
            self.assertEqual(provider.sends, 0)
            await provider.account_input(original)
            with (
                patch.object(provider, "clock", return_value=original.context.deadline),
                self.assertRaises(RuntimeError),
            ):
                await provider.generate(original)
            self.assertEqual(provider.sends, 0)
            await provider.account_input(original)
            results = await asyncio.gather(
                provider.generate(original),
                provider.generate(original),
                return_exceptions=True,
            )
            self.assertEqual(sum(isinstance(result, InferenceResult) for result in results), 1)
            self.assertEqual(sum(isinstance(result, RuntimeError) for result in results), 1)
            self.assertEqual(provider.sends, 1)
            self.assertEqual(provider.evaluations, 1)
            self.assertIsNone(provider.ready)
        finally:
            provider.close()

    async def test_prepared_repack_discards_abandoned_candidate(self) -> None:
        await self._assert_prepared_repack(fail_repack=False)

    async def test_prepared_repack_failure_discards_replacement(self) -> None:
        await self._assert_prepared_repack(fail_repack=True)

    async def _assert_prepared_repack(self, *, fail_repack: bool) -> None:
        second = ToolProposal("next", ALIAS, JsonObject())

        class RepackingProvider(PreparedProvider):
            async def account_input(
                self, request: InferenceRequest
            ) -> ProviderInputAccounting | None:
                if len(self.requests) == 1:
                    self.window = self.bound(request) + request.token_budget
                evidence = await super().account_input(request)
                if fail_repack and len(self.requests) == 2 and len(self.accounted) > 3:
                    raise RuntimeError("untrusted-repack-canary")
                return evidence

            async def generate(self, request: InferenceRequest) -> InferenceResult:
                await asyncio.sleep(0.01)
                result = await super().generate(request)
                if len(self.requests) == 2:
                    return InferenceResult(
                        request.context,
                        FinishReason.TOOL_CALLS,
                        proposals=(second,),
                    )
                return result

        provider = RepackingProvider()
        transport = Transport()
        limits = BudgetLimits(max_output_tokens=64, min_dispatch_interval=0.001)
        report = await self._run_prepared(provider, transport, limits=limits)
        self.assertEqual(report.stop, StopReason.PROVIDER if fail_repack else StopReason.COMPLETE)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(transport.calls, 2)
        self.assertEqual(provider.sends, 2 if fail_repack else 3)
        self.assertEqual(provider.evaluations, provider.sends)
        self.assertEqual(len(provider.accounted), 4)
        self.assertEqual(provider.discarded, 2 if fail_repack else 1)
        self.assertTrue(provider.closed)
        self.assertFalse(provider.busy)
        self.assertIsNone(provider.ready)
        self.assertIs(provider.requests[0], provider.accounted[0])
        self.assertIs(provider.requests[1], provider.accounted[1])
        abandoned, replacement = provider.accounted[-2:]
        self.assertEqual(abandoned.context, replacement.context)
        self.assertGreater(len(abandoned.messages), len(replacement.messages))
        self.assertEqual(replacement.messages[-1].tool_call_id, second.call_id)
        self.assertFalse(any(sent is abandoned for sent in provider.requests))
        if not fail_repack:
            self.assertIs(provider.requests[-1], replacement)
            self.assertEqual(report.omitted_context_sources, (1,))
        else:
            self.assertFalse(any(sent is replacement for sent in provider.requests))
        assert report.budget is not None
        self.assertEqual(
            report.budget.reserved_input_tokens,
            sum(provider.bound(request) for request in provider.requests),
        )
        self.assertEqual(report.budget.reserved_output_tokens, provider.sends * 64)
        replay = replay_export(self.store.export_ledger_run(SCOPE, "run"))
        self.assertEqual(replay.snapshot, self.store.load(SCOPE))
        self.assertNotIn("canary", replay.report)

    async def test_prepared_unsupported_evidence_disposes_without_send(self) -> None:
        provider = PreparedProvider()
        transport = Transport()
        account = provider.account_input

        async def unsupported(request: InferenceRequest) -> None:
            await account(request)

        with patch.object(provider, "account_input", side_effect=unsupported):
            report = await self._run_prepared(provider, transport)
        self.assertEqual(report.stop, StopReason.PROVIDER)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(provider.sends, 0)
        self.assertEqual(provider.evaluations, 0)
        self.assertEqual(transport.calls, 0)
        self.assertEqual(provider.discarded, 1)
        self.assertTrue(provider.closed)
        self.assertIsNone(provider.ready)

    async def test_prepared_mandatory_overflow_disposes_without_send(self) -> None:
        provider = PreparedProvider()
        provider.window = 1
        transport = Transport()
        report = await self._run_prepared(provider, transport)
        self.assertEqual(report.stop, StopReason.LIMIT)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(provider.sends, 0)
        self.assertEqual(provider.evaluations, 0)
        self.assertEqual(transport.calls, 0)
        self.assertEqual(provider.discarded, 1)
        self.assertTrue(provider.closed)
        self.assertIsNone(provider.ready)

    async def test_prepared_cancellation_after_preparation(self) -> None:
        provider = PreparedProvider()
        transport = Transport()
        account = provider.account_input
        entered = asyncio.Event()

        async def hold(request: InferenceRequest) -> ProviderInputAccounting | None:
            evidence = await account(request)
            entered.set()
            await asyncio.sleep(10)
            return evidence

        with patch.object(provider, "account_input", side_effect=hold):
            task = asyncio.create_task(self._run_prepared(provider, transport))
            await asyncio.wait_for(entered.wait(), 1)
            self.assertIsNotNone(provider.ready)
            task.cancel()
            with self.assertRaises(RunCancelled) as caught:
                await task
        self.assertEqual(caught.exception.report.stop, StopReason.CANCELLED)
        self.assertEqual(provider.sends, 0)
        self.assertEqual(provider.evaluations, 0)
        self.assertEqual(transport.calls, 0)
        self.assertEqual(provider.discarded, 1)
        self.assertTrue(provider.closed)
        self.assertIsNone(provider.ready)

    async def test_prepared_failure_after_consumption_never_refunds_or_dispatches(self) -> None:
        provider = PreparedProvider()
        transport = Transport()
        limits = BudgetLimits(max_output_tokens=64)
        with patch.object(
            Provider, "generate", side_effect=RuntimeError("untrusted-generation-canary")
        ):
            report = await self._run_prepared(provider, transport, limits=limits)
        self.assertEqual(report.stop, StopReason.PROVIDER)
        self.assertEqual(report.ledger_coverage, LedgerCoverage.STOPPED)
        self.assertEqual(provider.sends, 1)
        self.assertEqual(provider.evaluations, 1)
        self.assertEqual(transport.calls, 0)
        self.assertEqual(provider.discarded, 0)
        self.assertTrue(provider.closed)
        self.assertFalse(provider.busy)
        self.assertIsNone(provider.ready)
        assert report.budget is not None
        self.assertEqual(report.budget.reserved_input_tokens, provider.bound(provider.accounted[0]))
        self.assertEqual(report.budget.reserved_output_tokens, 64)
        events = self.store.query_ledger_events(SCOPE, "run")
        self.assertEqual(events[-2].kind, EventKind.PROVIDER_FAILED)
        self.assertNotIn(b"canary", self.path.read_bytes())

    async def test_prepared_cancellation_after_consumption_never_dispatches(self) -> None:
        provider = PreparedProvider()
        transport = Transport()
        entered = asyncio.Event()

        async def hold(request: InferenceRequest) -> InferenceResult:
            entered.set()
            await asyncio.sleep(10)
            return InferenceResult(request.context, FinishReason.STOP)

        with patch.object(Provider, "generate", side_effect=hold):
            task = asyncio.create_task(
                self._run_prepared(provider, transport, limits=BudgetLimits(max_output_tokens=64))
            )
            await asyncio.wait_for(entered.wait(), 1)
            self.assertIsNone(provider.ready)
            self.assertTrue(provider.busy)
            task.cancel()
            with self.assertRaises(RunCancelled) as caught:
                await task
        report = caught.exception.report
        self.assertEqual(report.stop, StopReason.CANCELLED)
        self.assertEqual(provider.sends, 1)
        self.assertEqual(provider.evaluations, 1)
        self.assertEqual(transport.calls, 0)
        self.assertEqual(provider.discarded, 0)
        self.assertTrue(provider.closed)
        self.assertFalse(provider.busy)
        self.assertIsNone(provider.ready)
        assert report.budget is not None
        self.assertEqual(report.budget.reserved_input_tokens, provider.bound(provider.accounted[0]))
        self.assertEqual(report.budget.reserved_output_tokens, 64)

