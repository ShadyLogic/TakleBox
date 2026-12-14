"""Synthetic orchestration contracts; no live provider or server."""

import asyncio
import unittest
from unittest.mock import patch

from taklebox.core.contracts import (
    EvidenceLevel,
    ExecutionStatus,
    FinishReason,
    InferenceRequest,
    InferenceResult,
    JsonObject,
    OperationContext,
    ProviderCapabilities,
    RawToolResult,
    ToolDescriptor,
    ToolProposal,
    ToolRef,
)
from taklebox.core.engine import FixtureGrant, RunLimits, StopReason, run_fixture
from taklebox.core.registry import ToolRegistry
from taklebox.core.validation import MAX_ARGUMENT_BYTES

SCHEMA = JsonObject(
    '{"type":"object","properties":{"query":{"type":"string"}},'
    '"required":["query"],"additionalProperties":false}'
)
REF = ToolRef("alpha", "lookup", SCHEMA.digest())
REGISTRY = ToolRegistry.build((ToolDescriptor(REF, SCHEMA),))
ALIAS = REGISTRY.entries[0].alias
GRANTS = (FixtureGrant(REF, ("value",)),)


class Provider:
    def __init__(self, proposals: tuple[ToolProposal, ...]) -> None:
        self.proposals = proposals
        self.requests: list[InferenceRequest] = []

    async def capabilities(self, context: OperationContext) -> ProviderCapabilities:
        return ProviderCapabilities(True)

    async def generate(self, request: InferenceRequest) -> InferenceResult:
        self.requests.append(request)
        index = len(self.requests) - 1
        if index < len(self.proposals):
            return InferenceResult(
                request.context, FinishReason.TOOL_CALLS, proposals=(self.proposals[index],)
            )
        return InferenceResult(request.context, FinishReason.STOP, "unverified model text")


class Transport:
    def __init__(self, mode: str = "normal") -> None:
        self.mode = mode
        self.calls: list[ToolRef] = []

    async def connect(self, context: OperationContext) -> None:
        pass

    async def discover(self, context: OperationContext) -> tuple[ToolDescriptor, ...]:
        return (REGISTRY.entries[0].descriptor,)

    async def close(self, context: OperationContext) -> None:
        pass

    async def call(
        self, tool: ToolRef, arguments: JsonObject, context: OperationContext
    ) -> RawToolResult:
        self.calls.append(tool)
        if self.mode == "timeout":
            await asyncio.sleep(10)
        if self.mode == "exception":
            raise RuntimeError("synthetic-private-error")
        return RawToolResult(
            context,
            self.mode == "error",
            (JsonObject('{"text":"synthetic-canary"}'),),
            JsonObject('{"value":"sample","private":"synthetic-canary"}'),
        )


def context(seconds: float = 5) -> OperationContext:
    return OperationContext("run", "engine", asyncio.get_running_loop().time() + seconds)


def proposal(
    args: str = '{"query":"sample"}', alias: str = ALIAS, call_id: str = "one"
) -> ToolProposal:
    return ToolProposal(call_id, alias, JsonObject(args))


class EngineTests(unittest.IsolatedAsyncioTestCase):
    async def test_bounded_read_and_paired_result(self) -> None:
        provider = Provider((proposal(),))
        transport = Transport()
        report = await run_fixture(provider, transport, REGISTRY, GRANTS, "lookup", context())
        self.assertEqual(report.stop, StopReason.COMPLETE)
        self.assertEqual(report.dispatched, 1)
        self.assertEqual(transport.calls, [REF])
        self.assertEqual(report.outcomes[0].status, ExecutionStatus.SUCCESS)
        self.assertEqual(report.outcomes[0].evidence, EvidenceLevel.PROTOCOL)
        self.assertIsNone(report.outcomes[0].state_changed)
        history = provider.requests[1].messages
        self.assertEqual(history[-1].tool_call_id, "one")
        self.assertEqual(JsonObject(history[-1].text).to_mapping()["data"], {"value": "sample"})
        self.assertNotIn("synthetic-canary", history[-1].text)

    async def test_ungranted_and_invalid_proposals_do_not_dispatch(self) -> None:
        for args, alias, grants, stop in (
            ('{"query":"sample"}', ALIAS, (), StopReason.DENIED),
            ('{"query":"sample"}', "unknown", GRANTS, StopReason.DENIED),
            ("{}", ALIAS, GRANTS, StopReason.INVALID),
            ('{"query":true}', ALIAS, GRANTS, StopReason.INVALID),
            ('{"query":"sample","extra":1}', ALIAS, GRANTS, StopReason.INVALID),
        ):
            with self.subTest(args=args, alias=alias):
                provider = Provider((proposal(args, alias),))
                transport = Transport()
                report = await run_fixture(
                    provider, transport, REGISTRY, grants, "lookup", context()
                )
                self.assertEqual(report.stop, stop)
                self.assertEqual(report.dispatched, 0)
                self.assertEqual(transport.calls, [])
                self.assertEqual(len(provider.requests), 1)

    async def test_effective_schema_is_checked_after_projected_validation(self) -> None:
        weaker = JsonObject('{"type":"object","properties":{}}')
        provider = Provider((proposal("{}"),))
        transport = Transport()
        # Synthetic projection drift: the effective schema still requires query.
        with patch("taklebox.core.registry._project_schema", return_value=weaker):
            report = await run_fixture(provider, transport, REGISTRY, GRANTS, "lookup", context())
        self.assertEqual(report.stop, StopReason.INVALID)
        self.assertEqual(report.outcomes[0].status, ExecutionStatus.INVALID)
        self.assertEqual(report.dispatched, 0)
        self.assertEqual(transport.calls, [])

    async def test_oversized_arguments_do_not_dispatch(self) -> None:
        arguments = JsonObject.from_mapping({"query": "x" * MAX_ARGUMENT_BYTES})
        provider = Provider((ToolProposal("one", ALIAS, arguments),))
        transport = Transport()
        report = await run_fixture(
            provider,
            transport,
            REGISTRY,
            GRANTS,
            "lookup",
            context(),
            RunLimits(max_context_bytes=1048576),
        )
        self.assertEqual(report.stop, StopReason.INVALID)
        self.assertEqual(report.dispatched, 0)
        self.assertEqual(transport.calls, [])

    async def test_budget_and_duplicate_call_id(self) -> None:
        for limit, stop in ((1, StopReason.LIMIT), (2, StopReason.INVALID)):
            with self.subTest(limit=limit):
                provider = Provider((proposal(), proposal()))
                transport = Transport()
                report = await run_fixture(
                    provider,
                    transport,
                    REGISTRY,
                    GRANTS,
                    "lookup",
                    context(),
                    RunLimits(max_calls=limit),
                )
                self.assertEqual(report.stop, stop)
                self.assertEqual(transport.calls, [REF])
                self.assertEqual(report.dispatched, 1)

    async def test_ambiguous_result_stops_without_retry(self) -> None:
        for mode in ("error", "exception", "timeout"):
            with self.subTest(mode=mode):
                provider = Provider((proposal(),))
                transport = Transport(mode)
                report = await run_fixture(
                    provider,
                    transport,
                    REGISTRY,
                    GRANTS,
                    "lookup",
                    context(),
                    RunLimits(request_timeout=0.1),
                )
                self.assertEqual(report.stop, StopReason.UNCERTAIN)
                self.assertEqual(report.outcomes[0].status, ExecutionStatus.UNKNOWN)
                self.assertIsNone(report.outcomes[0].state_changed)
                self.assertEqual(transport.calls, [REF])
                self.assertEqual(len(provider.requests), 1)
                self.assertNotIn("synthetic-private-error", repr(report))

    async def test_expired_deadline_and_context_limit(self) -> None:
        for deadline, size, stop in (
            (-1.0, 65536, StopReason.TIMEOUT),
            (5.0, 1, StopReason.LIMIT),
        ):
            with self.subTest(stop=stop):
                provider = Provider((proposal(),))
                transport = Transport()
                report = await run_fixture(
                    provider,
                    transport,
                    REGISTRY,
                    GRANTS,
                    "lookup",
                    context(deadline),
                    RunLimits(max_context_bytes=size),
                )
                self.assertEqual(report.stop, stop)
                self.assertEqual(provider.requests, [])
                self.assertEqual(transport.calls, [])

    async def test_cancellation_propagates_without_retry(self) -> None:
        provider = Provider((proposal(),))
        transport = Transport("timeout")
        task = asyncio.create_task(
            run_fixture(provider, transport, REGISTRY, GRANTS, "lookup", context())
        )
        async with asyncio.timeout(1):
            while not transport.calls:
                await asyncio.sleep(0.001)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(transport.calls, [REF])
        self.assertEqual(len(provider.requests), 1)
