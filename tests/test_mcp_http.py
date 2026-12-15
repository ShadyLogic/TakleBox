"""Real loopback HTTP fixtures exercising the pinned SDK's wire protocol."""

import asyncio
import json
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import httpx

from taklebox.config import InferenceConfig, ServerConfig
from taklebox.core.approval import OperatorDecision
from taklebox.core.contracts import (
    Effect,
    EvidenceLevel,
    FailureKind,
    FinishReason,
    InferenceRequest,
    InferenceResult,
    JsonObject,
    OperationContext,
    ProviderCapabilities,
    ToolProposal,
)
from taklebox.core.engine import (
    FixtureGrant,
    FixtureTarget,
    StopReason,
    fixture_input_bound,
    run_controlled,
    run_fixture,
)
from taklebox.core.policy import (
    ActionEffect,
    ActionScope,
    EffectiveAction,
    PolicyGrant,
    PolicySnapshot,
    registry_digest,
)
from taklebox.core.ports import ToolTransport
from taklebox.core.registry import ToolRegistry
from taklebox.providers.ollama import OllamaProvider
from taklebox.transports.mcp_http import MCPHTTPTransport, TransportFailure


class Fixture:
    def __init__(self) -> None:
        self.mode = "normal"
        self.redirect: str | None = None
        self.requests: list[str] = []
        self.call_started = threading.Event()
        self.release_call = threading.Event()
        self.calls: list[str] = []
        self.cursors: list[str | None] = []
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                pass

            def do_POST(self) -> None:
                fixture.requests.append(self.path)
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if fixture.redirect is not None and self.path == "/mcp":
                    self.send_response(307)
                    self.send_header("Location", fixture.redirect)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                method = body["method"]
                params = body.get("params", {})
                if method.startswith("notifications/"):
                    self.send_response(202)
                    self.end_headers()
                    return
                if method == "initialize":
                    result = {
                        "protocolVersion": params["protocolVersion"],
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "fixture", "version": "1"},
                    }
                elif method == "tools/list":
                    cursor = params.get("cursor")
                    fixture.cursors.append(cursor)
                    name = "lookup" if cursor is None or fixture.mode == "duplicate" else "other"
                    schema = {
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                        "required": ["query"],
                        "additionalProperties": False,
                    }
                    if fixture.mode == "changed" and cursor is None:
                        schema["description"] = "Changed schema"
                    result = {
                        "tools": [
                            {
                                "name": name,
                                "description": "Synthetic read",
                                "inputSchema": schema,
                                "annotations": {"readOnlyHint": True},
                            }
                        ]
                    }
                    if cursor is None or fixture.mode == "cycle":
                        result["nextCursor"] = "page2"
                elif method == "tools/call":
                    fixture.calls.append(params["name"])
                    fixture.call_started.set()
                    if fixture.mode == "hold_call":
                        fixture.release_call.wait(timeout=10)
                    result = {
                        "content": [{"type": "text", "text": "fixture"}],
                        "structuredContent": {"status": "ok"},
                        "isError": fixture.mode == "tool_error",
                    }
                else:
                    self.send_response(400)
                    self.end_headers()
                    return
                data = json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": result}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    # Expected when the client times out or cancels an in-flight call.
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/mcp"

    def close(self) -> None:
        self.release_call.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


def context(seconds: float = 5.0) -> OperationContext:
    return OperationContext("fixture", "operation", asyncio.get_running_loop().time() + seconds)


class MCPHTTPTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.fixture = Fixture()
        self.addCleanup(self.fixture.close)

    def transport(self, name: str = "alpha", **kwargs: Any) -> MCPHTTPTransport:
        return MCPHTTPTransport(ServerConfig(name, self.fixture.url), **kwargs)

    async def test_wire_pagination_namespaces_and_call(self) -> None:
        alpha: ToolTransport = self.transport(allowed_calls=("lookup",))
        beta: ToolTransport = self.transport("beta")
        await alpha.connect(context())
        await beta.connect(context())
        try:
            a_tools = await alpha.discover(context())
            b_tools = await beta.discover(context())
            self.assertEqual(self.fixture.cursors, [None, "page2", None, "page2"])
            self.assertEqual([tool.ref.name for tool in a_tools], ["lookup", "other"])
            registry = ToolRegistry.build(a_tools + b_tools)
            self.assertEqual(len(registry.entries), 4)
            self.assertTrue(all(tool.effect == Effect.UNKNOWN for tool in a_tools))
            self.assertEqual(a_tools[0].annotations.to_mapping()["readOnlyHint"], True)
            args = JsonObject('{"query":"sample"}')
            result = await alpha.call(a_tools[0].ref, args, context())
            self.assertFalse(result.is_error)
            self.assertEqual(result.structured, JsonObject('{"status":"ok"}'))
            self.assertEqual(self.fixture.calls, ["lookup"])
            with self.assertRaises(TransportFailure):
                await alpha.call(b_tools[0].ref, args, context())
            with self.assertRaises(TransportFailure):
                await beta.call(b_tools[0].ref, args, context())
            self.assertEqual(self.fixture.calls, ["lookup"])
        finally:
            await beta.close(context())
            await alpha.close(context())
        with self.assertRaises(TransportFailure):
            await alpha.discover(context())

    async def test_cycle_duplicate_and_page_limit(self) -> None:
        for mode, pages in (("cycle", 20), ("duplicate", 20), ("normal", 1)):
            with self.subTest(mode=mode, pages=pages):
                self.fixture.mode = mode
                transport = self.transport(max_pages=pages)
                await transport.connect(context())
                try:
                    with self.assertRaises(TransportFailure):
                        await transport.discover(context())
                finally:
                    await transport.close(context())
        self.assertEqual(self.fixture.calls, [])

    async def test_stale_schema_rejected_before_dispatch(self) -> None:
        transport = self.transport(allowed_calls=("lookup",))
        await transport.connect(context())
        try:
            tools = await transport.discover(context())
            self.fixture.mode = "changed"
            with self.assertRaises(TransportFailure) as failure:
                await transport.call(tools[0].ref, JsonObject('{"query":"sample"}'), context())
            self.assertFalse(failure.exception.may_have_dispatched)
            self.assertEqual(self.fixture.calls, [])
        finally:
            await transport.close(context())

    async def test_tool_error_and_result_limit(self) -> None:
        transport = self.transport(allowed_calls=("lookup",))
        await transport.connect(context())
        try:
            tools = await transport.discover(context())
            self.fixture.mode = "tool_error"
            raw = await transport.call(tools[0].ref, JsonObject('{"query":"sample"}'), context())
            self.assertTrue(raw.is_error)
        finally:
            await transport.close(context())
        limited = self.transport(allowed_calls=("lookup",), max_result_bytes=1)
        await limited.connect(context())
        try:
            tools = await limited.discover(context())
            with self.assertRaises(TransportFailure) as failure:
                await limited.call(tools[0].ref, JsonObject('{"query":"sample"}'), context())
            self.assertTrue(failure.exception.may_have_dispatched)
            self.assertEqual(self.fixture.calls, ["lookup", "lookup"])
        finally:
            await limited.close(context())

    async def test_expired_deadline_and_remote_rejection(self) -> None:
        transport = self.transport()
        with self.assertRaises(TransportFailure) as failure:
            await transport.connect(context(-1))
        self.assertEqual(failure.exception.kind, FailureKind.TIMEOUT)
        self.assertEqual(self.fixture.cursors, [])
        with self.assertRaises(ValueError):
            MCPHTTPTransport(ServerConfig("remote", "https://example.invalid/mcp"))

    async def test_bounded_engine_with_both_sdk_adapters(self) -> None:
        transport = self.transport(allowed_calls=("lookup",))
        await transport.connect(context())
        try:
            tools = await transport.discover(context())
            registry = ToolRegistry.build(tools)
            ref = tools[0].ref
            alias = registry.project((ref,))[0].alias
            chat_calls: list[dict[str, Any]] = []

            async def reply(request: httpx.Request) -> httpx.Response:
                if request.url.path == "/api/show":
                    return httpx.Response(200, json={"model_info": {}, "capabilities": ["tools"]})
                body = json.loads(request.content)
                chat_calls.append(body)
                message: dict[str, object] = {"role": "assistant", "content": "fixture answer"}
                if len(chat_calls) == 1:
                    message["tool_calls"] = [
                        {"function": {"name": alias, "arguments": {"query": "sample"}}}
                    ]
                else:
                    self.assertEqual(body["messages"][-1]["role"], "tool")
                    observed = json.loads(body["messages"][-1]["content"])
                    self.assertEqual(observed["evidence"], "PROTOCOL")
                    self.assertEqual(observed["data"], {"status": "ok"})
                return httpx.Response(
                    200,
                    json={
                        "model": "fixture-model",
                        "created_at": "2026-12-14T00:00:00Z",
                        "done": True,
                        "done_reason": "stop",
                        "message": message,
                    },
                )

            provider = OllamaProvider(
                InferenceConfig("ollama", "http://127.0.0.1:11434", "fixture-model"),
                transport=httpx.MockTransport(reply),
            )
            report = await run_fixture(
                provider,
                transport,
                registry,
                (FixtureGrant(ref, ("status",)),),
                "lookup sample",
                context(),
            )
            self.assertEqual(report.stop, StopReason.COMPLETE)
            self.assertEqual(report.dispatched, 1)
            self.assertEqual(report.outcomes[0].evidence, EvidenceLevel.PROTOCOL)
            self.assertEqual(self.fixture.calls, ["lookup"])
            self.assertEqual(len(chat_calls), 2)
        finally:
            await transport.close(context())

    async def test_controlled_approval_gates_actual_wire_call(self) -> None:
        transport = self.transport(allowed_calls=("lookup",))
        await transport.connect(context())
        try:
            registry = ToolRegistry.build(await transport.discover(context()))
            ref = next(
                entry.descriptor.ref
                for entry in registry.entries
                if entry.descriptor.ref.name == "lookup"
            )
            alias = registry.project((ref,))[0].alias

            class Provider:
                async def capabilities(self, context: OperationContext) -> ProviderCapabilities:
                    return ProviderCapabilities(True)

                async def generate(self, request: InferenceRequest) -> InferenceResult:
                    if len(request.messages) > 1:
                        return InferenceResult(request.context, FinishReason.STOP, "unverified")
                    proposal = ToolProposal("one", alias, JsonObject('{"query":"sample"}'))
                    return InferenceResult(
                        request.context, FinishReason.TOOL_CALLS, proposals=(proposal,)
                    )

            target = FixtureTarget(
                ref.server_id, self.fixture.url, transport, (FixtureGrant(ref, ("status",)),)
            )
            scope = ActionScope(
                "operator",
                "agent",
                "fixture",
                registry_digest(registry),
                "config",
                "policy",
                "integration",
                "state",
            )
            grant = PolicyGrant(ref, target.destination, ActionEffect.MUTATION)
            policy = PolicySnapshot(scope, (grant,))

            async def approve(action: EffectiveAction) -> OperatorDecision:
                self.assertEqual(action.ref, ref)
                return OperatorDecision.APPROVE

            denied = await run_controlled(
                Provider(),
                target,
                lambda: (policy, registry),
                "lookup",
                context(),
                input_bound=fixture_input_bound,
            )
            self.assertEqual(denied.stop, StopReason.DENIED)
            self.assertEqual(denied.dispatched, 0)
            self.assertEqual(self.fixture.calls, [])
            admitted = await run_controlled(
                Provider(),
                target,
                lambda: (policy, registry),
                "lookup",
                context(),
                input_bound=fixture_input_bound,
                approve=approve,
            )
            self.assertEqual(admitted.stop, StopReason.COMPLETE)
            self.assertEqual(admitted.dispatched, 1)
            self.assertEqual(self.fixture.calls, ["lookup"])
            self.assertEqual(admitted.outcomes[0].evidence, EvidenceLevel.PROTOCOL)
        finally:
            await transport.close(context())

    async def test_cli_discovery_never_dispatches(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.yaml"
            source = Path("examples/agent.yaml").read_text(encoding="utf-8")
            path.write_text(
                source.replace("http://127.0.0.1:8000/mcp", self.fixture.url),
                encoding="utf-8",
            )
            result = await asyncio.to_thread(
                subprocess.run,
                [
                    sys.executable,
                    "-m",
                    "taklebox",
                    "discover",
                    str(path),
                    "--server",
                    "fixture",
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=15,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(result.stderr)
        output = json.loads(result.stdout)
        self.assertEqual(output["mode"], "discovery_only")
        self.assertFalse(output["execution_enabled"])
        self.assertEqual([tool["name"] for tool in output["tools"]], ["lookup", "other"])
        self.assertTrue(all(tool["effect"] == "unknown" for tool in output["tools"]))
        self.assertEqual(self.fixture.cursors, [None, "page2"])
        self.assertEqual(self.fixture.calls, [])

    async def test_distinct_endpoints_never_cross_dispatch(self) -> None:
        other = Fixture()
        self.addCleanup(other.close)
        alpha = self.transport(allowed_calls=("lookup",))
        beta = MCPHTTPTransport(ServerConfig("beta", other.url), allowed_calls=("lookup",))
        self.assertNotEqual(self.fixture.url, other.url)
        await alpha.connect(context())
        await beta.connect(context())
        try:
            a_tools = await alpha.discover(context())
            b_tools = await beta.discover(context())
            registry = ToolRegistry.build(a_tools + b_tools)
            self.assertEqual(len(registry.entries), 4)
            self.assertEqual(self.fixture.cursors, [None, "page2"])
            self.assertEqual(other.cursors, [None, "page2"])
            args = JsonObject('{"query":"sample"}')
            with self.assertRaises(TransportFailure):
                await alpha.call(b_tools[0].ref, args, context())
            with self.assertRaises(TransportFailure):
                await beta.call(a_tools[0].ref, args, context())
            self.assertEqual(self.fixture.calls, [])
            self.assertEqual(other.calls, [])
            await alpha.call(a_tools[0].ref, args, context())
            self.assertEqual(self.fixture.calls, ["lookup"])
            self.assertEqual(other.calls, [])
            await beta.call(b_tools[0].ref, args, context())
            self.assertEqual(self.fixture.calls, ["lookup"])
            self.assertEqual(other.calls, ["lookup"])
        finally:
            await beta.close(context())
            await alpha.close(context())

    async def test_redirects_do_not_reach_other_destination(self) -> None:
        other = Fixture()
        self.addCleanup(other.close)
        for target in (self.fixture.url.replace("/mcp", "/alternate"), other.url):
            with self.subTest(target=target):
                self.fixture.redirect = target
                self.fixture.requests.clear()
                transport = self.transport()
                with self.assertRaises(TransportFailure):
                    await transport.connect(context())
                self.assertTrue(self.fixture.requests)
                self.assertTrue(all(path == "/mcp" for path in self.fixture.requests))
                self.assertEqual(other.requests, [])
                self.assertEqual(self.fixture.calls, [])
                self.assertEqual(other.calls, [])
                await transport.close(context())

    async def test_inflight_timeout_clears_snapshot_and_does_not_retry(self) -> None:
        transport = self.transport(allowed_calls=("lookup",))
        await transport.connect(context())
        try:
            tools = await transport.discover(context())
            self.fixture.mode = "hold_call"
            args = JsonObject('{"query":"sample"}')
            with self.assertRaises(TransportFailure) as failure:
                await transport.call(tools[0].ref, args, context(1))
            self.assertTrue(self.fixture.call_started.is_set())
            self.assertEqual(failure.exception.kind, FailureKind.TIMEOUT)
            self.assertTrue(failure.exception.may_have_dispatched)
            with self.assertRaises(TransportFailure) as stale:
                await transport.call(tools[0].ref, args, context())
            self.assertFalse(stale.exception.may_have_dispatched)
            self.assertEqual(self.fixture.calls, ["lookup"])
        finally:
            self.fixture.release_call.set()
            await transport.close(context())

    async def test_inflight_cancellation_propagates_and_clears_snapshot(self) -> None:
        transport = self.transport(allowed_calls=("lookup",))
        await transport.connect(context())
        try:
            tools = await transport.discover(context())
            self.fixture.mode = "hold_call"
            args = JsonObject('{"query":"sample"}')
            task = asyncio.create_task(transport.call(tools[0].ref, args, context(5)))
            try:
                async with asyncio.timeout(3):
                    while not self.fixture.call_started.is_set():
                        await asyncio.sleep(0.005)
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            with self.assertRaises(TransportFailure) as stale:
                await transport.call(tools[0].ref, args, context())
            self.assertFalse(stale.exception.may_have_dispatched)
            self.assertEqual(self.fixture.calls, ["lookup"])
        finally:
            self.fixture.release_call.set()
            await transport.close(context())
