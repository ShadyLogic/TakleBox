"""Core contract invariants, using no external providers or services."""

import asyncio
import unittest

from taklebox.core.contracts import (
    Effect,
    EvidenceLevel,
    ExecutionOutcome,
    ExecutionStatus,
    FailureKind,
    FinishReason,
    InferenceRequest,
    InferenceResult,
    JsonObject,
    Message,
    OperationContext,
    ProjectedTool,
    ProviderCapabilities,
    RawToolResult,
    Role,
    TokenUsage,
    ToolDescriptor,
    ToolProposal,
    ToolRef,
)
from taklebox.core.ports import InferenceProvider, ToolTransport

CONTEXT = OperationContext("run", "operation", 100.0)
SCHEMA = JsonObject('{"type":"object","properties":{"query":{"type":"string"}}}')
REF = ToolRef("alpha", "lookup", SCHEMA.digest())
PROPOSAL = ToolProposal("call-1", "alpha_lookup", JsonObject('{"query":"sample"}'))


class ContractTests(unittest.TestCase):
    def test_canonical_snapshot_and_detached_copy(self) -> None:
        value = JsonObject('{"b":2,"a":{"nested":1}}')
        same = JsonObject('{"a":{"nested":1}, "b":2}')
        self.assertEqual(value.digest(), same.digest())
        detached = value.to_mapping()
        detached["a"] = None
        self.assertEqual(value, same)
        for invalid in ("[]", '{"a":1,"a":2}', '{"a":NaN}', '{"a":1e999}'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                JsonObject(invalid)

    def test_version_and_deadline(self) -> None:
        for deadline in (0.0, -1.0, float("inf"), float("nan")):
            with self.subTest(deadline=deadline), self.assertRaises(ValueError):
                OperationContext("run", "operation", deadline)
        with self.assertRaises(ValueError):
            OperationContext("run", "operation", 100.0, version=2)

    def test_tool_identity_and_schema_binding(self) -> None:
        self.assertNotEqual(REF, ToolRef("beta", "lookup", SCHEMA.digest()))
        self.assertNotEqual(REF, ToolRef("alpha", "lookup", JsonObject().digest()))
        descriptor = ToolDescriptor(REF, SCHEMA, annotations=JsonObject('{"readOnlyHint":true}'))
        self.assertEqual(descriptor.effect, Effect.UNKNOWN)
        with self.assertRaises(ValueError):
            ToolDescriptor(REF, JsonObject())
        with self.assertRaises(ValueError):
            ToolRef("alpha", "lookup", "not-a-digest")
        projected = ProjectedTool("alpha_lookup", REF, JsonObject())
        self.assertNotEqual(projected.schema.digest(), REF.schema_digest)

    def test_message_pairing_and_alias_collision(self) -> None:
        user = Message(Role.USER, "lookup")
        assistant = Message(Role.ASSISTANT, proposals=(PROPOSAL,))
        result = Message(Role.TOOL, "fixture", tool_call_id="call-1")
        request = InferenceRequest(CONTEXT, (user, assistant, result))
        self.assertEqual(request.messages[-1], result)
        for history in (
            (user, assistant),
            (user, result),
            (assistant, user),
            (assistant, result, assistant, result),
        ):
            with self.subTest(history=history), self.assertRaises(ValueError):
                InferenceRequest(CONTEXT, history)
        with self.assertRaises(ValueError):
            Message(Role.USER, proposals=(PROPOSAL,))
        with self.assertRaises(ValueError):
            Message(Role.TOOL)
        a = ProjectedTool("lookup", REF, SCHEMA)
        b = ProjectedTool("lookup", ToolRef("beta", "lookup", SCHEMA.digest()), SCHEMA)
        with self.assertRaises(ValueError):
            InferenceRequest(CONTEXT, (user,), tools=(a, b))

    def test_finish_and_failure_consistency(self) -> None:
        self.assertEqual(
            InferenceResult(CONTEXT, FinishReason.TOOL_CALLS, proposals=(PROPOSAL,)).proposals,
            (PROPOSAL,),
        )
        InferenceResult(CONTEXT, FinishReason.ERROR, failure=FailureKind.TIMEOUT)
        for finish in (FinishReason.STOP, FinishReason.LENGTH, FinishReason.ERROR):
            with self.subTest(finish=finish), self.assertRaises(ValueError):
                InferenceResult(CONTEXT, finish, proposals=(PROPOSAL,))
        with self.assertRaises(ValueError):
            InferenceResult(CONTEXT, FinishReason.TOOL_CALLS, proposals=(PROPOSAL, PROPOSAL))
        with self.assertRaises(ValueError):
            TokenUsage(input_tokens=-1)

    def test_outcome_evidence(self) -> None:
        ExecutionOutcome(CONTEXT, ExecutionStatus.SUCCESS, EvidenceLevel.PROTOCOL, None)
        ExecutionOutcome(CONTEXT, ExecutionStatus.SUCCESS, EvidenceLevel.APPLICATION, False)
        ExecutionOutcome(
            CONTEXT, ExecutionStatus.UNKNOWN, EvidenceLevel.NONE, None, FailureKind.TIMEOUT
        )
        for status, evidence, changed in (
            (ExecutionStatus.SUCCESS, EvidenceLevel.PROTOCOL, True),
            (ExecutionStatus.SUCCESS, EvidenceLevel.NONE, False),
            (ExecutionStatus.UNKNOWN, EvidenceLevel.PROTOCOL, False),
            (ExecutionStatus.TIMEOUT, EvidenceLevel.NONE, None),
            (ExecutionStatus.DENIED, EvidenceLevel.APPLICATION, False),
            (ExecutionStatus.REJECTED, EvidenceLevel.NONE, False),
        ):
            with self.subTest(status=status, evidence=evidence), self.assertRaises(ValueError):
                ExecutionOutcome(CONTEXT, status, evidence, changed)

    def test_payload_repr_omits_synthetic_canary(self) -> None:
        secret = "synthetic-canary"
        payload = JsonObject.from_mapping({"value": secret})
        self.assertNotIn(secret, repr(ToolProposal("id", "alias", payload)))
        self.assertNotIn(secret, repr(RawToolResult(CONTEXT, False, (payload,), payload)))
        self.assertNotIn(secret, repr(Message(Role.USER, secret)))


class FakeProvider:
    async def capabilities(self, context: OperationContext) -> ProviderCapabilities:
        return ProviderCapabilities(tool_calling=True, context_window=4096)

    async def generate(self, request: InferenceRequest) -> InferenceResult:
        return InferenceResult(request.context, FinishReason.TOOL_CALLS, proposals=(PROPOSAL,))


class FakeTransport:
    def __init__(self) -> None:
        self.calls = 0

    async def connect(self, context: OperationContext) -> None:
        pass

    async def discover(self, context: OperationContext) -> tuple[ToolDescriptor, ...]:
        return (ToolDescriptor(REF, SCHEMA),)

    async def call(
        self, tool: ToolRef, arguments: JsonObject, context: OperationContext
    ) -> RawToolResult:
        self.calls += 1
        return RawToolResult(context, False)

    async def close(self, context: OperationContext) -> None:
        pass


def test_independent_ports() -> None:
    async def exercise() -> None:
        provider: InferenceProvider = FakeProvider()
        fake = FakeTransport()
        transport: ToolTransport = fake
        await transport.connect(CONTEXT)
        try:
            assert (await provider.capabilities(CONTEXT)).tool_calling
            descriptors = await transport.discover(CONTEXT)
            result = await provider.generate(InferenceRequest(CONTEXT, (Message(Role.USER),)))
            assert result.proposals == (PROPOSAL,)
            assert fake.calls == 0
            raw = await transport.call(descriptors[0].ref, result.proposals[0].arguments, CONTEXT)
            assert raw.context == CONTEXT and fake.calls == 1
        finally:
            await transport.close(CONTEXT)

    asyncio.run(exercise())
