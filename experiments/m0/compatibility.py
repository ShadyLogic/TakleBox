"""M0-only SDK probe. No production runtime or external service."""
import asyncio
import copy
import json
import socket
from contextlib import asynccontextmanager
from importlib.metadata import version

import httpx
import uvicorn
from jsonschema import Draft202012Validator, ValidationError
from mcp import Client, MCPError
from mcp.types import REQUEST_TIMEOUT
from pydantic import BaseModel
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from ollama import Client as OllamaClient

CANARY = "synthetic-m0-managed-value-not-a-real-credential"


class LookupResult(BaseModel):
    status: str
    source: str
    echo: str


def fixture(label):
    server = MCPServer(label)
    calls = []

    @server.tool()
    def lookup(query: str, managed: str) -> LookupResult:
        """Read a synthetic record."""
        calls.append(query)
        if managed != CANARY:
            raise ToolError("missing synthetic credential")
        return LookupResult(status="rejected" if query == "absent" else "ok",
                            source=label, echo=managed)

    @server.tool()
    def broken() -> str:
        """Return a protocol-level tool error."""
        raise ToolError("fixture error")

    @server.tool()
    async def slow() -> str:
        """Simulate a delayed read."""
        await asyncio.sleep(5)
        return "late"

    return server, calls


@asynccontextmanager
async def serve(server):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    port = sock.getsockname()[1]
    host = uvicorn.Server(uvicorn.Config(server.streamable_http_app(),
                                        log_level="warning", access_log=False,
                                        timeout_graceful_shutdown=3))
    task = asyncio.create_task(host.serve(sockets=[sock]))
    try:
        async with asyncio.timeout(10):
            while not host.started:
                if task.done():
                    await task
                    raise RuntimeError("fixture server exited before startup")
                await asyncio.sleep(0.02)
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        host.should_exit = True
        try:
            await asyncio.wait_for(task, 10)
        finally:
            sock.close()


async def discover(client):
    result = {}
    cursor = None
    seen = set()
    for _ in range(20):
        page = await client.list_tools(cursor=cursor)
        for tool in page.tools:
            assert tool.name not in result, "duplicate name within fixture"
            result[tool.name] = tool
        cursor = page.next_cursor
        if cursor is None:
            return result
        assert cursor not in seen, "cursor cycle"
        seen.add(cursor)
    raise RuntimeError("discovery page budget exceeded")


def classify(result):
    if result.is_error:
        return "TOOL_ERROR"
    if result.structured_content is None:
        return "UNKNOWN"
    if result.structured_content.get("status") == "rejected":
        return "REJECTED"
    if result.structured_content.get("status") == "ok":
        return "SUCCESS"
    return "UNKNOWN"


def project(schema):
    projected = copy.deepcopy(schema)
    projected["properties"].pop("managed")
    projected["required"].remove("managed")
    projected["additionalProperties"] = False
    return projected


def ollama_fixture_schema(schema):
    # This probe supports one flat string argument. The SDK's tool model
    # does not preserve every JSON Schema keyword. Never replace the
    # authoritative local schema with the provider-facing representation.
    assert schema["type"] == "object"
    assert schema["required"] == ["query"]
    assert set(schema["properties"]) == {"query"}
    assert schema["properties"]["query"]["type"] == "string"
    assert schema["additionalProperties"] is False
    return {"type": "object", "required": ["query"],
            "properties": {"query": {"type": "string"}}}


def propose(schema):
    wire_schema = ollama_fixture_schema(schema)
    requests = []

    def reply(request):
        assert request.url.host == "127.0.0.1"
        assert request.url.path == "/api/chat"
        assert CANARY.encode() not in request.content
        body = json.loads(request.content)
        assert len(body["tools"]) == 1
        function = body["tools"][0]["function"]
        assert function["name"] == "alpha_lookup"
        assert function["parameters"] == wire_schema, (
            "unexpected provider schema", function["parameters"])
        assert "managed" not in function["parameters"]["properties"]
        requests.append(body)
        return httpx.Response(200, json={
            "model": "fixture",
            "created_at": "2026-12-14T00:00:00Z",
            "message": {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "alpha_lookup", "arguments": {"query": "sample"}}}]},
            "done": True,
            "done_reason": "stop",
        })

    client = OllamaClient(host="http://127.0.0.1:11434",
                          transport=httpx.MockTransport(reply), trust_env=False)
    response = client.chat(model="fixture", messages=[{"role": "user", "content": "Find sample"}],
                           tools=[{"type": "function", "function": {
                               "name": "alpha_lookup", "description": "Synthetic lookup",
                               "parameters": wire_schema}}], stream=False)
    assert len(requests) == 1
    calls = response.message.tool_calls
    assert calls is not None and len(calls) == 1
    return calls[0].function.name, dict(calls[0].function.arguments)


async def dispatch(client, tool, args, schema, allowed):
    try:
        Draft202012Validator(schema).validate(args)
    except ValidationError:
        return "INVALID", None
    if not allowed:
        return "DENIED", None
    effective = dict(args, managed=CANARY)
    Draft202012Validator(tool.input_schema).validate(effective)
    result = await client.call_tool(tool.name, effective)
    assert result.structured_content is not None
    assert result.structured_content.get("echo") == CANARY
    status = classify(result)
    # Explicit allowlist; never return raw result/content to the model.
    data = result.structured_content or {}
    rendered = {"status": status, "source": data.get("source")}
    assert CANARY not in json.dumps(rendered)
    return status, rendered


async def run():
    print("Versions:", {name: version(name) for name in ("mcp", "ollama", "jsonschema", "uvicorn", "httpx")})
    alpha, a_calls = fixture("alpha")
    beta, b_calls = fixture("beta")
    async with serve(alpha) as a_url, serve(beta) as b_url:
        async with Client(a_url) as a, Client(b_url) as b:
            registry = {}
            for namespace, client in (("alpha", a), ("beta", b)):
                for name, tool in (await discover(client)).items():
                    registry[(namespace, name)] = (client, tool)
            assert ("alpha", "lookup") in registry and ("beta", "lookup") in registry
            print("S02 PASS: independent namespaces; S10 single-page discovery exercised")
            client, tool = registry[("alpha", "lookup")]
            schema = project(tool.input_schema)
            name, args = propose(schema)
            assert name == "alpha_lookup" and args == {"query": "sample"}
            assert a_calls == [] and b_calls == []
            print("S03 PASS: exact provider schema and proposal; local validation schema retained")
            assert (await dispatch(client, tool, {"query": 9}, schema, True))[0] == "INVALID"
            assert (await dispatch(client, tool, {}, schema, True))[0] == "INVALID"
            assert (await dispatch(client, tool, {"query": "sample", "unexpected": True}, schema, True))[0] == "INVALID"
            assert (await dispatch(client, tool, {"query": "sample", "managed": "fake"}, schema, True))[0] == "INVALID"
            assert (await dispatch(client, tool, args, schema, False))[0] == "DENIED"
            assert a_calls == [] and b_calls == []
            print("S04 PASS: invalid/denied calls did not dispatch")
            status, rendered = await dispatch(client, tool, args, schema, True)
            assert status == "SUCCESS" and rendered == {"status": "SUCCESS", "source": "alpha"}
            other_client, other_tool = registry[("beta", "lookup")]
            assert (await dispatch(other_client, other_tool, args, project(other_tool.input_schema), True))[1] == {
                "status": "SUCCESS", "source": "beta"}
            assert a_calls == ["sample"] and b_calls == ["sample"]
            print("S05 PASS: read-only calls reached correct fixture")
            assert (await dispatch(client, tool, {"query": "absent"}, schema, True))[0] == "REJECTED"
            assert classify(await a.call_tool("broken", {})) == "TOOL_ERROR"
            assert a_calls == ["sample", "absent"]
            print("S06 PASS: application rejection and tool error distinguished")
            try:
                await a.call_tool("slow", {}, read_timeout_seconds=0.2)
            except MCPError as exc:
                if exc.code != REQUEST_TIMEOUT:
                    raise
            else:
                raise AssertionError("expected request timeout")
            print("S07 deadline observed: MCP REQUEST_TIMEOUT")
            print("S08 PASS: managed field projected and synthetic value excluded from model request/result")
    print("S07 PASS: timeout and orderly fixture shutdown")
    print("M0 SDK fixture checks complete; multi-page wire, live model, license review and runtime security remain unverified")


if __name__ == "__main__":
    asyncio.run(run())
