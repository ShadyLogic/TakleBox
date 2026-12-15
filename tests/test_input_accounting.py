"""Request-specific accounting contracts with a synthetic serializer only."""

import asyncio
import unittest
from dataclasses import replace

from taklebox.core.contracts import (
    InferenceRequest,
    InferenceResult,
    JsonObject,
    JsonValue,
    Message,
    OperationContext,
    ProjectedTool,
    ProviderCapabilities,
    ProviderInputAccounting,
    Role,
    ToolRef,
)
from taklebox.core.input_accounting import (
    AccountedInput,
    AccountingError,
    AccountingStop,
    account_request,
)

SCHEMA = JsonObject('{"type":"object","properties":{}}')
TOOL = ProjectedTool("lookup", ToolRef("fixture", "lookup", SCHEMA.digest()), SCHEMA)


def request() -> InferenceRequest:
    return InferenceRequest(
        OperationContext("run", "turn", asyncio.get_running_loop().time() + 5),
        (Message(Role.SYSTEM, "identity"), Message(Role.USER, "café")),
        (TOOL,),
        token_budget=16,
    )


class LegacyProvider:
    async def capabilities(self, context: OperationContext) -> ProviderCapabilities:
        return ProviderCapabilities(True, 4096)

    async def generate(self, request: InferenceRequest) -> InferenceResult:
        raise AssertionError("accounting must not generate")


class FixtureProvider(LegacyProvider):
    """Synthetic one-token-per-serialized-byte model, not a real tokenizer."""

    def __init__(self, window: int = 4096) -> None:
        self.window = window
        self.requests: list[InferenceRequest] = []
        self.override: ProviderInputAccounting | None = None

    @staticmethod
    def bound(request: InferenceRequest) -> int:
        messages: list[JsonValue] = [
            {
                "role": message.role.value,
                "text": message.text,
                "result": message.tool_call_id,
                "calls": [
                    {
                        "id": proposal.call_id,
                        "alias": proposal.alias,
                        "arguments": proposal.arguments.to_mapping(),
                    }
                    for proposal in message.proposals
                ],
            }
            for message in request.messages
        ]
        tools: list[JsonValue] = [
            {"alias": tool.alias, "schema": tool.schema.to_mapping(), "text": tool.description}
            for tool in request.tools
        ]
        payload = JsonObject.from_mapping(
            {
                "template": "fixture-v1",
                "messages": messages,
                "tools": tools,
                "options": request.options.to_mapping(),
                "output": request.token_budget,
            }
        )
        return len(payload.text) + 32

    async def account_input(self, request: InferenceRequest) -> ProviderInputAccounting | None:
        self.requests.append(request)
        if self.override is not None:
            return self.override
        return ProviderInputAccounting(True, self.window, self.bound(request))


class AccountingTests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_window_and_one_token_overflow(self) -> None:
        original = request()
        bound = FixtureProvider.bound(original)
        provider = FixtureProvider(bound + original.token_budget)
        result = await account_request(provider, original)
        self.assertEqual(result, AccountedInput(bound, 16, bound + 16))
        self.assertIs(provider.requests[0], original)
        provider.window -= 1
        with self.assertRaises(AccountingError) as caught:
            await account_request(provider, original)
        self.assertEqual(caught.exception.reason, AccountingStop.WINDOW)
        self.assertEqual(len(provider.requests), 2)

    async def test_schema_options_and_unicode_are_reaccounted(self) -> None:
        original = request()
        provider = FixtureProvider()
        first = await account_request(provider, original)
        changed = replace(
            original,
            tools=(replace(TOOL, description="changed schema description"),),
            messages=(Message(Role.USER, "東京" * 20),),
            options=JsonObject('{"fixture":true}'),
        )
        second = await account_request(provider, changed)
        self.assertGreater(second.input_tokens, first.input_tokens)
        self.assertEqual(second.input_tokens, FixtureProvider.bound(changed))
        self.assertIs(provider.requests[-1], changed)

    async def test_unknown_and_invalid_evidence_fail_closed(self) -> None:
        provider = FixtureProvider()
        for evidence, reason in (
            (ProviderInputAccounting(False, 4096, 100), AccountingStop.UNSUPPORTED),
            (ProviderInputAccounting(True, None, 100), AccountingStop.UNSUPPORTED),
            (ProviderInputAccounting(True, 4096, None), AccountingStop.UNSUPPORTED),
            (ProviderInputAccounting(True, True, 100), AccountingStop.INVALID),
            (ProviderInputAccounting(True, 4096, True), AccountingStop.INVALID),
            (ProviderInputAccounting(True, 4096, 0), AccountingStop.INVALID),
            (ProviderInputAccounting(True, 4096, 1048577), AccountingStop.INVALID),
        ):
            with self.subTest(reason=reason):
                provider.override = evidence
                with self.assertRaises(AccountingError) as caught:
                    await account_request(provider, request())
                self.assertEqual(caught.exception.reason, reason)
        with self.assertRaises(AccountingError) as caught:
            await account_request(LegacyProvider(), request())
        self.assertEqual(caught.exception.reason, AccountingStop.UNSUPPORTED)

    async def test_invalid_output_reserve_precedes_provider(self) -> None:
        provider = FixtureProvider()
        for invalid in (True, 32769):
            with self.subTest(output=invalid), self.assertRaises(AccountingError):
                await account_request(provider, replace(request(), token_budget=invalid))
        self.assertEqual(provider.requests, [])

    async def test_deadline_and_cancellation_propagation(self) -> None:
        entered = asyncio.Event()

        class SlowProvider(FixtureProvider):
            async def account_input(self, request: InferenceRequest) -> ProviderInputAccounting:
                entered.set()
                await asyncio.sleep(10)
                return ProviderInputAccounting(True, 4096, 100)

        provider = SlowProvider()
        original = request()
        expired = replace(
            original,
            context=replace(original.context, deadline=asyncio.get_running_loop().time() + 0.01),
        )
        with self.assertRaises(AccountingError) as caught:
            await account_request(provider, expired)
        self.assertEqual(caught.exception.reason, AccountingStop.DEADLINE)
        entered.clear()
        task = asyncio.create_task(account_request(provider, request()))
        await asyncio.wait_for(entered.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

    async def test_provider_error_sanitized(self) -> None:
        class BrokenProvider(FixtureProvider):
            async def account_input(self, request: InferenceRequest) -> ProviderInputAccounting:
                raise RuntimeError("private-diagnostic-canary")

        with self.assertRaises(AccountingError) as caught:
            await account_request(BrokenProvider(), request())
        self.assertEqual(caught.exception.reason, AccountingStop.PROVIDER)
        self.assertNotIn("canary", str(caught.exception))
