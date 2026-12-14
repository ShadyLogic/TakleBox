"""Real loopback HTTP fixtures exercising the pinned SDK's wire protocol."""

import asyncio
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from taklebox.config import ServerConfig
from taklebox.core.contracts import Effect, FailureKind, JsonObject, OperationContext
from taklebox.core.ports import ToolTransport
from taklebox.core.registry import ToolRegistry
from taklebox.transports.mcp_http import MCPHTTPTransport, TransportFailure


class Fixture:
    def __init__(self) -> None:
        self.mode = "normal"
        self.calls: list[str] = []
        self.cursors: list[str | None] = []
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                pass

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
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
                    result = {
                        "content": [{"type": "text", "text": "fixture"}],
                        "structuredContent": {"status": "ok"},
                        "isError": fixture.mode == "tool_error",
                    }
                else:
                    self.send_response(400)
                    self.end_headers()
                    return
                data = json.dumps(
                    {"jsonrpc": "2.0", "id": body["id"], "result": result}
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/mcp"

    def close(self) -> None:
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
