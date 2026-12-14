"""Built-in offline M1 demonstration; no configured endpoints or live tools."""

import asyncio

from taklebox.core.contracts import (
    Effect,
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
from taklebox.core.engine import FixtureGrant, RunLimits, run_fixture
from taklebox.core.registry import ToolRegistry

_SCHEMA = JsonObject(
    '{"type":"object","properties":{"query":{"type":"string"}},'
    '"required":["query"],"additionalProperties":false}'
)
_REF = ToolRef("fixture", "lookup", _SCHEMA.digest())
_DESCRIPTOR = ToolDescriptor(_REF, _SCHEMA, effect=Effect.READ_ONLY)


class _DemoTransport:
    def __init__(self) -> None:
        self.connected = False
        self.calls = 0

    async def connect(self, context: OperationContext) -> None:
        self.connected = True

    async def discover(self, context: OperationContext) -> tuple[ToolDescriptor, ...]:
        if not self.connected:
            raise RuntimeError("fixture not connected")
        return (_DESCRIPTOR,)

    async def call(
        self, tool: ToolRef, arguments: JsonObject, context: OperationContext
    ) -> RawToolResult:
        if (
            not self.connected
            or tool != _REF
            or arguments.to_mapping() != {"query": "sample"}
            or self.calls
        ):
            raise RuntimeError("unexpected fixture call")
        self.calls += 1
        return RawToolResult(
            context, False, structured=JsonObject('{"value":"synthetic record"}')
        )

    async def close(self, context: OperationContext) -> None:
        self.connected = False


class _DemoProvider:
    async def capabilities(self, context: OperationContext) -> ProviderCapabilities:
        return ProviderCapabilities(True)

    async def generate(self, request: InferenceRequest) -> InferenceResult:
        if len(request.messages) == 1:
            proposal = ToolProposal(
                "demo-read", request.tools[0].alias, JsonObject('{"query":"sample"}')
            )
            return InferenceResult(
                request.context, FinishReason.TOOL_CALLS, proposals=(proposal,)
            )
        observed = JsonObject(request.messages[-1].text).to_mapping()
        if observed.get("data") != {"value": "synthetic record"}:
            raise RuntimeError("unexpected fixture result")
        return InferenceResult(
            request.context, FinishReason.STOP, "Synthetic record received."
        )


async def run_demo() -> dict[str, object]:
    """Use only fixed in-memory fixtures and the actual bounded engine."""
    context = OperationContext("demo", "demo", asyncio.get_running_loop().time() + 5)
    transport = _DemoTransport()
    await transport.connect(context)
    try:
        registry = ToolRegistry.build(await transport.discover(context))
        report = await run_fixture(
            _DemoProvider(),
            transport,
            registry,
            (FixtureGrant(_REF, ("value",)),),
            "Lookup the synthetic sample.",
            context,
            RunLimits(max_calls=1, request_timeout=2),
        )
    finally:
        await transport.close(context)
    return {
        "mode": "offline_synthetic",
        "stop": report.stop.value,
        "dispatch_attempts": report.dispatched,
        "fixture_calls": transport.calls,
        "outcomes": [
            {
                "status": item.status.value,
                "evidence": item.evidence.value,
                "state_changed": item.state_changed,
            }
            for item in report.outcomes
        ],
        "unverified_model_text": report.final_text,
        "live_execution_enabled": False,
    }
