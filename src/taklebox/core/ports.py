"""Async boundary contracts. Implementations must enforce caller deadlines."""

from typing import Protocol, runtime_checkable

from taklebox.core.contracts import (
    InferenceRequest,
    InferenceResult,
    JsonObject,
    OperationContext,
    ProviderCapabilities,
    ProviderInputAccounting,
    RawToolResult,
    ToolDescriptor,
    ToolRef,
)


class InferenceProvider(Protocol):
    """Propose actions only; never dispatch tools."""

    async def capabilities(self, context: OperationContext) -> ProviderCapabilities: ...

    async def generate(self, request: InferenceRequest) -> InferenceResult: ...


@runtime_checkable
class AccountingProvider(InferenceProvider, Protocol):
    """Optional trusted preflight port; no generation during accounting."""

    async def account_input(self, request: InferenceRequest) -> ProviderInputAccounting | None:
        """Discover current support/window and bound complete input by the deadline."""
        ...


class ToolTransport(Protocol):
    """One configured server connection; only the executor may call it."""

    async def connect(self, context: OperationContext) -> None: ...

    async def discover(self, context: OperationContext) -> tuple[ToolDescriptor, ...]: ...

    async def call(
        self, tool: ToolRef, arguments: JsonObject, context: OperationContext
    ) -> RawToolResult: ...

    async def close(self, context: OperationContext) -> None: ...
