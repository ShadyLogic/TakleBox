"""Bounded, loopback-only MCP Streamable HTTP adapter for M1 fixtures."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import cast
from urllib.parse import urlsplit

import httpx2
from mcp import Client, MCPError
from mcp.client.streamable_http import streamable_http_client
from mcp.types import REQUEST_TIMEOUT

from taklebox.config import ServerConfig
from taklebox.core.contracts import (
    FailureKind,
    JsonMapping,
    JsonObject,
    OperationContext,
    RawToolResult,
    ToolDescriptor,
    ToolRef,
)
from taklebox.core.registry import MAX_TOOLS


class TransportFailure(RuntimeError):
    """Sanitized failure; a dispatched call may have had an effect."""

    def __init__(self, kind: FailureKind, *, may_have_dispatched: bool = False) -> None:
        self.kind = kind
        self.may_have_dispatched = may_have_dispatched
        super().__init__(kind.value)


def _kind(exc: Exception) -> FailureKind:
    if isinstance(exc, TransportFailure):
        return exc.kind
    if isinstance(exc, (TimeoutError, httpx2.TimeoutException)):
        return FailureKind.TIMEOUT
    if isinstance(exc, MCPError) and exc.code == REQUEST_TIMEOUT:
        return FailureKind.TIMEOUT
    if isinstance(exc, ExceptionGroup) and len(exc.exceptions) == 1:
        return _kind(exc.exceptions[0])
    if isinstance(exc, (ValueError, TypeError)):
        return FailureKind.MALFORMED
    return FailureKind.TRANSPORT


class MCPHTTPTransport:
    """One configured server. Each operation owns and closes its SDK session."""

    def __init__(
        self,
        config: ServerConfig,
        *,
        allowed_calls: tuple[str, ...] = (),
        max_pages: int = 20,
        max_result_bytes: int = 65536,
    ) -> None:
        parsed = urlsplit(config.url)
        if (
            config.transport != "streamable_http"
            or parsed.hostname not in ("127.0.0.1", "::1")
            or parsed.scheme not in ("http", "https")
            or parsed.username is not None
            or parsed.password is not None
            or parsed.port == 0
            or "?" in config.url
            or "#" in config.url
            or any(char.isspace() or ord(char) < 32 for char in config.url)
            or "\\" in config.url
        ):
            raise ValueError("M1 MCP transport requires a literal loopback endpoint")
        if not config.id.strip() or not 1 <= max_pages <= 20:
            raise ValueError("invalid transport configuration")
        if not 1 <= max_result_bytes <= 1048576:
            raise ValueError("invalid result byte limit")
        if len(set(allowed_calls)) != len(allowed_calls):
            raise ValueError("duplicate allowed call")
        if any(not name.strip() or any(c in name for c in "*?[]") for name in allowed_calls):
            raise ValueError("invalid allowed call")
        self._config = config
        self._url = httpx2.URL(config.url)
        self._allowed = frozenset(allowed_calls)
        self._max_pages = max_pages
        self._max_result_bytes = max_result_bytes
        self._connected = False
        self._busy = False
        self._snapshot: tuple[ToolDescriptor, ...] = ()

    async def _guard(self, request: httpx2.Request) -> None:
        if request.url != self._url or request.method not in ("GET", "POST", "DELETE"):
            raise TransportFailure(FailureKind.TRANSPORT)
        for name in ("authorization", "proxy-authorization", "cookie"):
            if name in request.headers:
                del request.headers[name]

    @staticmethod
    def _deadline(context: OperationContext) -> float:
        remaining = context.deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise TransportFailure(FailureKind.TIMEOUT)
        return remaining

    @asynccontextmanager
    async def _session(self, context: OperationContext) -> AsyncIterator[Client]:
        remaining = self._deadline(context)
        if self._busy:
            raise TransportFailure(FailureKind.UNSUPPORTED)
        self._busy = True
        try:
            async with asyncio.timeout_at(context.deadline):
                async with httpx2.AsyncClient(
                    trust_env=False,
                    follow_redirects=False,
                    timeout=remaining,
                    event_hooks={"request": [self._guard]},
                ) as http:
                    stream = streamable_http_client(
                        str(self._url), http_client=http, max_sse_event_size=1048576
                    )
                    async with Client(
                        stream, mode="legacy", cache=None, read_timeout_seconds=remaining
                    ) as client:
                        if client.server_capabilities.tools is None:
                            raise TransportFailure(FailureKind.UNSUPPORTED)
                        yield client
        finally:
            self._busy = False

    async def connect(self, context: OperationContext) -> None:
        if self._connected:
            raise TransportFailure(FailureKind.UNSUPPORTED)
        try:
            async with self._session(context):
                pass
        except Exception as exc:
            raise TransportFailure(_kind(exc)) from None
        self._connected = True

    async def _list(self, client: Client) -> tuple[ToolDescriptor, ...]:
        cursor: str | None = None
        seen: set[str] = set()
        tools: dict[str, ToolDescriptor] = {}
        for _ in range(self._max_pages):
            page = await client.list_tools(cursor=cursor, cache_mode="refresh")
            for tool in page.tools:
                if tool.name in tools or len(tools) >= MAX_TOOLS:
                    raise TransportFailure(FailureKind.MALFORMED)
                schema = JsonObject.from_mapping(cast(JsonMapping, tool.input_schema))
                annotations = JsonObject()
                if tool.annotations is not None:
                    data = tool.annotations.model_dump(
                        mode="json", by_alias=True, exclude_none=True
                    )
                    annotations = JsonObject.from_mapping(cast(JsonMapping, data))
                ref = ToolRef(self._config.id, tool.name, schema.digest())
                tools[tool.name] = ToolDescriptor(ref, schema, tool.description or "", annotations)
            cursor = page.next_cursor
            if cursor is None:
                return tuple(tools[name] for name in sorted(tools))
            if cursor in seen or not cursor or len(cursor) > 4096:
                raise TransportFailure(FailureKind.MALFORMED)
            seen.add(cursor)
        raise TransportFailure(FailureKind.UNSUPPORTED)

    async def discover(self, context: OperationContext) -> tuple[ToolDescriptor, ...]:
        if not self._connected or self._busy:
            raise TransportFailure(FailureKind.UNSUPPORTED)
        self._snapshot = ()
        try:
            async with self._session(context) as client:
                snapshot = await self._list(client)
        except Exception as exc:
            raise TransportFailure(_kind(exc)) from None
        self._snapshot = snapshot
        return snapshot

    async def call(
        self, tool: ToolRef, arguments: JsonObject, context: OperationContext
    ) -> RawToolResult:
        if (
            not self._connected
            or self._busy
            or tool.server_id != self._config.id
            or tool.name not in self._allowed
            or tool not in {entry.ref for entry in self._snapshot}
        ):
            raise TransportFailure(FailureKind.UNSUPPORTED)
        dispatched = False
        try:
            async with self._session(context) as client:
                # Refresh in the same session as the call; never auto-retry a changed tool.
                fresh = await self._list(client)
                if fresh != self._snapshot:
                    raise TransportFailure(FailureKind.MALFORMED)
                remaining = self._deadline(context)
                dispatched = True
                result = await client.session.call_tool(
                    tool.name, arguments.to_mapping(), read_timeout_seconds=remaining
                )
                content = tuple(
                    JsonObject.from_mapping(
                        cast(JsonMapping, part.model_dump(mode="json", by_alias=True))
                    )
                    for part in result.content
                )
                structured = (
                    JsonObject.from_mapping(cast(JsonMapping, result.structured_content))
                    if result.structured_content is not None
                    else None
                )
                total = sum(len(item.text.encode("utf-8")) for item in content)
                if structured is not None:
                    total += len(structured.text.encode("utf-8"))
                if total > self._max_result_bytes:
                    raise TransportFailure(FailureKind.MALFORMED)
                raw = RawToolResult(context, result.is_error, content, structured)
            return raw
        except Exception as exc:
            self._snapshot = ()
            raise TransportFailure(_kind(exc), may_have_dispatched=dispatched) from None
        except asyncio.CancelledError:
            self._snapshot = ()
            raise

    async def close(self, context: OperationContext) -> None:
        if self._busy:
            raise TransportFailure(FailureKind.UNSUPPORTED)
        self._snapshot = ()
        self._connected = False
        self._deadline(context)
}
