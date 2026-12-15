"""Exercise the actual Ollama SDK against synthetic HTTP responses."""

import asyncio
import json
import os
import unittest
from unittest.mock import patch

import httpx

from taklebox.config import InferenceConfig
from taklebox.core.contracts import (
    FailureKind,
    FinishReason,
    InferenceRequest,
    JsonObject,
    Message,
    OperationContext,
    ProjectedTool,
    Role,
    ToolProposal,
    ToolRef,
)
from taklebox.core.input_accounting import AccountingError, AccountingStop, account_request
from taklebox.core.ports import InferenceProvider
from taklebox.providers.ollama import OllamaProvider, ProviderFailure

CONFIG = InferenceConfig("ollama", "http://127.0.0.1:11434", "fixture-model", (("num_ctx", 4096),))
SCHEMA = JsonObject(
    '{"type":"object","properties":{"query":{"type":"string"}},"required":["query"]}'
)
TOOL = ProjectedTool("alpha_lookup", ToolRef("alpha", "lookup", SCHEMA.digest()), SCHEMA)


def context(seconds: float = 5.0) -> OperationContext:
    return OperationContext("run", "generation", asyncio.get_running_loop().time() + seconds)


def chat_response(
    *, reason: str = "stop", calls: bool = True, name: str = "alpha_lookup"
) -> httpx.Response:
    message: dict[str, object] = {"role": "assistant", "content": "fixture response"}
    if calls:
        message["tool_calls"] = [{"function": {"name": name, "arguments": {"query": "sample"}}}]
    return httpx.Response(
        200,
        json={
            "model": "fixture-model",
            "created_at": "2026-12-14T00:00:00Z",
            "done": True,
            "done_reason": reason,
            "prompt_eval_count": 25,
            "eval_count": 10,
            "message": message,
        },
    )


class OllamaProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_proposal_and_wire_schema(self) -> None:
        seen: list[str] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request.url.path)
            self.assertNotIn("authorization", request.headers)
            self.assertNotIn("cookie", request.headers)
            self.assertEqual(request.url.host, "127.0.0.1")
            body = json.loads(request.content)
            self.assertEqual(body["model"], "fixture-model")
            if request.url.path == "/api/show":
                return httpx.Response(
                    200, json={"model_info": {}, "capabilities": ["completion", "tools"]}
                )
            self.assertEqual(body["tools"][0]["function"]["parameters"], SCHEMA.to_mapping())
            self.assertEqual(body["options"]["num_predict"], 64)
            self.assertEqual(body["options"]["num_ctx"], 4096)
            self.assertFalse(body["stream"])
            return chat_response()

        provider: InferenceProvider = OllamaProvider(
            CONFIG, max_tokens=64, transport=httpx.MockTransport(handler)
        )
        with patch.dict(os.environ, {"OLLAMA_API_KEY": "synthetic-canary"}):
            capabilities = await provider.capabilities(context())
            request = InferenceRequest(context(), (Message(Role.USER, "lookup"),), (TOOL,))
            result = await provider.generate(request)
        self.assertTrue(capabilities.tool_calling)
        self.assertEqual(capabilities.context_window, 4096)
        self.assertEqual(result.finish, FinishReason.TOOL_CALLS)
        self.assertEqual(result.proposals[0].call_id, "generation:0")
        self.assertEqual(result.proposals[0].arguments.to_mapping(), {"query": "sample"})
        self.assertEqual(seen, ["/api/show", "/api/show", "/api/chat"])
        self.assertEqual(result.usage.output_tokens if result.usage else None, 10)

    async def test_history_pairing_and_plain_completion(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            self.assertEqual(body["messages"][1]["tool_calls"][0]["function"]["name"], TOOL.alias)
            self.assertEqual(body["messages"][2]["tool_name"], TOOL.alias)
            self.assertEqual(body["messages"][2]["content"], "observed")
            return chat_response(calls=False)

        provider = OllamaProvider(CONFIG, transport=httpx.MockTransport(handler))
        proposal = ToolProposal("previous", TOOL.alias, JsonObject('{"query":"sample"}'))
        history = (
            Message(Role.USER, "lookup"),
            Message(Role.ASSISTANT, proposals=(proposal,)),
            Message(Role.TOOL, "observed", tool_call_id="previous"),
        )
        result = await provider.generate(InferenceRequest(context(), history))
        self.assertEqual(result.finish, FinishReason.STOP)
        self.assertEqual(result.proposals, ())

    async def test_unknown_model_capability_fails_closed(self) -> None:
        paths: list[str] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            paths.append(request.url.path)
            return httpx.Response(200, json={"model_info": {}})

        provider = OllamaProvider(CONFIG, transport=httpx.MockTransport(handler))
        result = await provider.generate(
            InferenceRequest(context(), (Message(Role.USER),), (TOOL,))
        )
        self.assertEqual(result.failure, FailureKind.UNSUPPORTED)
        self.assertEqual(paths, ["/api/show"])

    async def test_malformed_capability_response_fails_closed(self) -> None:
        paths: list[str] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            paths.append(request.url.path)
            return httpx.Response(200, json={"capabilities": ["tools"]})

        provider = OllamaProvider(CONFIG, transport=httpx.MockTransport(handler))
        result = await provider.generate(
            InferenceRequest(context(), (Message(Role.USER),), (TOOL,))
        )
        self.assertEqual(result.failure, FailureKind.MALFORMED)
        self.assertEqual(result.proposals, ())
        self.assertEqual(paths, ["/api/show"])

    async def test_unsupported_projection_and_options_never_send(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            self.fail("unsupported request must not send HTTP")

        provider = OllamaProvider(CONFIG, transport=httpx.MockTransport(handler))
        strict_schema = JsonObject('{"type":"object","properties":{},"additionalProperties":false}')
        tool = ProjectedTool("lookup", TOOL.ref, strict_schema)
        request = InferenceRequest(context(), (Message(Role.USER),), (tool,))
        self.assertEqual((await provider.generate(request)).failure, FailureKind.UNSUPPORTED)
        options = InferenceRequest(
            context(), (Message(Role.USER),), options=JsonObject('{"num_predict":-1}')
        )
        self.assertEqual((await provider.generate(options)).failure, FailureKind.UNSUPPORTED)

    async def test_length_and_unknown_alias(self) -> None:
        for reason, alias, expected in (
            ("length", TOOL.alias, FinishReason.LENGTH),
            ("stop", "unknown_alias", FinishReason.ERROR),
        ):
            with self.subTest(reason=reason, alias=alias):
                paths: list[str] = []

                async def handler(
                    request: httpx.Request,
                    reason: str = reason,
                    alias: str = alias,
                    paths: list[str] = paths,
                ) -> httpx.Response:
                    paths.append(request.url.path)
                    if request.url.path == "/api/show":
                        return httpx.Response(
                            200, json={"model_info": {}, "capabilities": ["tools"]}
                        )
                    return chat_response(reason=reason, name=alias)

                provider = OllamaProvider(CONFIG, transport=httpx.MockTransport(handler))
                request = InferenceRequest(context(), (Message(Role.USER),), (TOOL,))
                result = await provider.generate(request)
                self.assertEqual(paths, ["/api/show", "/api/chat"])
                self.assertEqual(result.finish, expected)
                self.assertEqual(result.proposals, ())
                if expected == FinishReason.ERROR:
                    self.assertEqual(result.failure, FailureKind.MALFORMED)

    async def test_error_and_redirect_are_not_retried(self) -> None:
        for status, failure in (
            (200, FailureKind.MALFORMED),
            (302, FailureKind.TRANSPORT),
            (500, FailureKind.TRANSPORT),
        ):
            with self.subTest(status=status):
                calls: list[str] = []

                async def handler(
                    request: httpx.Request, status: int = status, calls: list[str] = calls
                ) -> httpx.Response:
                    calls.append(request.url.path)
                    if status == 200:
                        return httpx.Response(200, text="synthetic-private-error")
                    return httpx.Response(
                        status,
                        text="synthetic-private-error",
                        headers={"Location": "https://example.invalid/"},
                    )

                provider = OllamaProvider(CONFIG, transport=httpx.MockTransport(handler))
                result = await provider.generate(InferenceRequest(context(), (Message(Role.USER),)))
                self.assertEqual(result.failure, failure)
                self.assertNotIn("synthetic-private-error", repr(result))
                self.assertEqual(calls, ["/api/chat"])

    async def test_deadline_and_cancellation(self) -> None:
        entered = asyncio.Event()

        async def handler(request: httpx.Request) -> httpx.Response:
            entered.set()
            await asyncio.sleep(10)
            return chat_response(calls=False)

        provider = OllamaProvider(CONFIG, transport=httpx.MockTransport(handler))
        request = InferenceRequest(context(0.05), (Message(Role.USER),))
        self.assertEqual((await provider.generate(request)).failure, FailureKind.TIMEOUT)
        entered.clear()
        task = asyncio.create_task(
            provider.generate(InferenceRequest(context(), (Message(Role.USER),)))
        )
        await asyncio.wait_for(entered.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        with self.assertRaises(ProviderFailure) as failure:
            await provider.capabilities(context(-1))
        self.assertEqual(failure.exception.kind, FailureKind.TIMEOUT)

    async def test_unverified_accounting_never_sends_http(self) -> None:
        async def handler(request: httpx.Request) -> httpx.Response:
            self.fail("unsupported accounting must not send HTTP")

        provider = OllamaProvider(CONFIG, transport=httpx.MockTransport(handler))
        request = InferenceRequest(context(), (Message(Role.USER, "lookup"),), (TOOL,))
        with self.assertRaises(AccountingError) as caught:
            await account_request(provider, request)
        self.assertEqual(caught.exception.reason, AccountingStop.UNSUPPORTED)

    def test_remote_endpoint_rejected(self) -> None:
        for endpoint in ("https://example.invalid", "http://127.0.0.1/path"):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                OllamaProvider(InferenceConfig("ollama", endpoint, "fixture", allow_remote=True))
