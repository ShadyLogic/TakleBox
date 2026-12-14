"""Bounded M1 fixture loop; no durable ledger, live authorization or credentials."""

import asyncio
from dataclasses import dataclass, field
from enum import StrEnum

from taklebox.core.contracts import (
    Effect,
    EvidenceLevel,
    ExecutionOutcome,
    ExecutionStatus,
    FailureKind,
    FinishReason,
    InferenceRequest,
    JsonObject,
    JsonValue,
    Message,
    OperationContext,
    RawToolResult,
    Role,
    ToolRef,
)
from taklebox.core.ports import InferenceProvider, ToolTransport
from taklebox.core.registry import ToolRegistry


class StopReason(StrEnum):
    COMPLETE = "complete"
    LIMIT = "limit"
    DENIED = "denied"
    INVALID = "invalid"
    PROVIDER = "provider"
    TIMEOUT = "timeout"
    UNCERTAIN = "uncertain"


@dataclass(frozen=True, slots=True)
class FixtureGrant:
    """Trusted fixture-only read classification, not a remote annotation or YAML grant."""

    ref: ToolRef
    result_fields: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RunLimits:
    max_calls: int = 8
    max_tokens: int = 1024
    request_timeout: float = 15
    max_result_bytes: int = 65536
    max_context_bytes: int = 65536

    def __post_init__(self) -> None:
        if (
            not 0 <= self.max_calls <= 100
            or not 1 <= self.max_tokens <= 32768
            or not 0 < self.request_timeout <= 300
            or not 1 <= self.max_result_bytes <= 1048576
            or not 1 <= self.max_context_bytes <= 1048576
        ):
            raise ValueError("invalid fixture run limits")


_DEFAULT_LIMITS = RunLimits()


@dataclass(frozen=True, slots=True)
class RunReport:
    stop: StopReason
    outcomes: tuple[ExecutionOutcome, ...]
    dispatched: int
    final_text: str = field(default="", repr=False)


def _matches(value: JsonValue, kind: JsonValue) -> bool:
    if kind == "string":
        return isinstance(value, str)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return False


def _valid(args: JsonObject, schema: JsonObject) -> bool:
    # Registry projection already rejects unsupported schema constraints.
    data = schema.to_mapping()
    properties = data.get("properties")
    required = data.get("required", [])
    values = args.to_mapping()
    if not isinstance(properties, dict) or not isinstance(required, list):
        return False
    if set(values) - set(properties) or any(
        not isinstance(name, str) or name not in values for name in required
    ):
        return False
    for name, value in values.items():
        spec = properties[name]
        if not isinstance(spec, dict) or not _matches(value, spec.get("type")):
            return False
    return True


def _size(value: str) -> int:
    return len(value.encode("utf-8"))


def _render(raw: RawToolResult, grant: FixtureGrant) -> str:
    # Never forward raw content blocks or unselected structured fields.
    selected: dict[str, JsonValue] = {}
    if raw.structured is not None:
        data = raw.structured.to_mapping()
        for key in grant.result_fields:
            value = data.get(key)
            if key in data and not isinstance(value, (dict, list)):
                selected[key] = value
    return JsonObject.from_mapping(
        {"status": "SUCCESS", "evidence": "PROTOCOL", "state_changed": None, "data": selected}
    ).text


async def run_fixture(
    provider: InferenceProvider,
    transport: ToolTransport,
    registry: ToolRegistry,
    grants: tuple[FixtureGrant, ...],
    objective: str,
    context: OperationContext,
    limits: RunLimits = _DEFAULT_LIMITS,
) -> RunReport:
    """Run against a trusted, already connected synthetic fixture only."""
    approved = {grant.ref: grant for grant in grants}
    if len(approved) != len(grants) or len({ref.server_id for ref in approved}) > 1:
        raise ValueError("duplicate or cross-server fixture grant")
    projected = registry.project(tuple(approved))
    exposed = {tool.alias: tool for tool in projected}
    for projected_tool in projected:
        if registry.resolve(projected_tool.alias).effect in (Effect.MUTATION, Effect.DESTRUCTIVE):
            raise ValueError("non-read-only fixture grant")

    messages = [Message(Role.USER, objective)]
    outcomes: list[ExecutionOutcome] = []
    dispatched = 0
    history_bytes = _size(objective)
    schema_bytes = sum(_size(tool.schema.text) + _size(tool.description) for tool in projected)
    seen: set[str] = set()
    loop = asyncio.get_running_loop()

    def report(stop: StopReason, text: str = "") -> RunReport:
        return RunReport(stop, tuple(outcomes), dispatched, text)

    def operation(label: str) -> OperationContext:
        deadline = min(context.deadline, loop.time() + limits.request_timeout)
        return OperationContext(context.run_id, f"{context.correlation_id}:{label}", deadline)

    for turn in range(limits.max_calls + 1):
        if loop.time() >= context.deadline:
            return report(StopReason.TIMEOUT)
        if history_bytes + schema_bytes > limits.max_context_bytes:
            return report(StopReason.LIMIT)
        inference = operation(f"inference:{turn}")
        try:
            async with asyncio.timeout_at(inference.deadline):
                result = await provider.generate(
                    InferenceRequest(
                        inference, tuple(messages), projected, token_budget=limits.max_tokens
                    )
                )
        except TimeoutError:
            return report(StopReason.TIMEOUT)
        except Exception:
            return report(StopReason.PROVIDER)
        if result.context != inference or loop.time() >= inference.deadline:
            return report(StopReason.PROVIDER)
        if result.usage is not None and result.usage.output_tokens is not None:
            if result.usage.output_tokens > limits.max_tokens:
                return report(StopReason.LIMIT)
        if result.finish == FinishReason.STOP:
            if _size(result.text) > limits.max_context_bytes:
                return report(StopReason.LIMIT)
            return report(StopReason.COMPLETE, result.text)
        if result.finish != FinishReason.TOOL_CALLS:
            return report(StopReason.PROVIDER)
        # M1 accepts one proposal per generation and stops on the first error.
        if len(result.proposals) != 1 or dispatched >= limits.max_calls:
            return report(StopReason.LIMIT)
        proposal = result.proposals[0]
        call_context = operation(f"call:{turn}")
        tool = exposed.get(proposal.alias)
        if tool is None:
            outcomes.append(
                ExecutionOutcome(call_context, ExecutionStatus.DENIED, EvidenceLevel.NONE, False)
            )
            return report(StopReason.DENIED)
        descriptor = registry.resolve(tool.alias)
        if (
            proposal.call_id in seen
            or not _valid(proposal.arguments, tool.schema)
            or not _valid(proposal.arguments, descriptor.effective_schema)
        ):
            outcomes.append(
                ExecutionOutcome(call_context, ExecutionStatus.INVALID, EvidenceLevel.NONE, False)
            )
            return report(StopReason.INVALID)
        addition = _size(result.text) + _size(proposal.arguments.text) + _size(proposal.alias)
        if history_bytes + schema_bytes + addition > limits.max_context_bytes:
            return report(StopReason.LIMIT)
        if loop.time() >= call_context.deadline:
            return report(StopReason.TIMEOUT)
        seen.add(proposal.call_id)
        dispatched += 1
        evidence = EvidenceLevel.NONE
        try:
            async with asyncio.timeout_at(call_context.deadline):
                raw = await transport.call(tool.ref, proposal.arguments, call_context)
            if raw.context != call_context or loop.time() >= call_context.deadline:
                raise ValueError("invalid or late tool response")
            evidence = EvidenceLevel.PROTOCOL
            if raw.is_error:
                raise ValueError("tool error does not establish no effect")
            rendered = _render(raw, approved[tool.ref])
            if _size(rendered) > limits.max_result_bytes:
                raise ValueError("rendered result exceeds budget")
        except Exception as exc:
            cause = FailureKind.TIMEOUT if isinstance(exc, TimeoutError) else None
            outcomes.append(
                ExecutionOutcome(call_context, ExecutionStatus.UNKNOWN, evidence, None, cause)
            )
            return report(StopReason.UNCERTAIN)
        outcomes.append(
            ExecutionOutcome(call_context, ExecutionStatus.SUCCESS, EvidenceLevel.PROTOCOL, None)
        )
        messages.extend(
            (
                Message(Role.ASSISTANT, result.text, (proposal,)),
                Message(Role.TOOL, rendered, tool_call_id=proposal.call_id),
            )
        )
        history_bytes += addition + _size(rendered)
    return report(StopReason.LIMIT)
