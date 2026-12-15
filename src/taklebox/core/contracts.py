"""Versioned, provider-neutral value contracts; no execution or I/O."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from enum import StrEnum
from typing import cast

CONTRACT_VERSION = 1

type JsonValue = None | bool | int | float | str | list[JsonValue] | dict[str, JsonValue]
type JsonMapping = dict[str, JsonValue]


def _nonempty(value: str, label: str) -> None:
    if not value.strip():
        raise ValueError(f"{label} must not be blank")


def _unique_object(pairs: list[tuple[str, JsonValue]]) -> JsonMapping:
    result: JsonMapping = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


@dataclass(frozen=True, slots=True)
class JsonObject:
    """Canonical JSON snapshot, with detached copies for adapters."""

    text: str = field(default="{}", repr=False)

    def __post_init__(self) -> None:
        value = json.loads(self.text, object_pairs_hook=_unique_object)
        if not isinstance(value, dict):
            raise ValueError("expected a JSON object")
        canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
        object.__setattr__(self, "text", canonical)

    @classmethod
    def from_mapping(cls, value: JsonMapping) -> JsonObject:
        return cls(json.dumps(value, allow_nan=False))

    def to_mapping(self) -> JsonMapping:
        return cast(JsonMapping, json.loads(self.text))

    def digest(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class OperationContext:
    """Caller-owned correlation and absolute monotonic deadline."""

    run_id: str
    correlation_id: str
    deadline: float
    version: int = CONTRACT_VERSION

    def __post_init__(self) -> None:
        _nonempty(self.run_id, "run ID")
        _nonempty(self.correlation_id, "correlation ID")
        if not math.isfinite(self.deadline) or self.deadline <= 0:
            raise ValueError("deadline must be finite and positive")
        if self.version != CONTRACT_VERSION:
            raise ValueError("unsupported contract version")


class Effect(StrEnum):
    UNKNOWN = "unknown"
    READ_ONLY = "read_only"
    MUTATION = "mutation"
    DESTRUCTIVE = "destructive"


@dataclass(frozen=True, slots=True)
class ToolRef:
    """Identity includes server namespace, original name and schema digest."""

    server_id: str
    name: str
    schema_digest: str

    def __post_init__(self) -> None:
        _nonempty(self.server_id, "server ID")
        _nonempty(self.name, "tool name")
        valid_hex = all(char in "0123456789abcdef" for char in self.schema_digest)
        if len(self.schema_digest) != 64 or not valid_hex:
            raise ValueError("invalid SHA-256 schema digest")


@dataclass(frozen=True, slots=True)
class ToolDescriptor:
    ref: ToolRef
    effective_schema: JsonObject
    description: str = field(default="", repr=False)
    annotations: JsonObject = field(default_factory=JsonObject, repr=False)
    effect: Effect = Effect.UNKNOWN

    def __post_init__(self) -> None:
        if self.ref.schema_digest != self.effective_schema.digest():
            raise ValueError("tool reference does not match effective schema")


@dataclass(frozen=True, slots=True)
class ProjectedTool:
    """Model-facing alias/schema; never a substitute for local validation."""

    alias: str
    ref: ToolRef
    schema: JsonObject
    description: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        _nonempty(self.alias, "provider alias")


@dataclass(frozen=True, slots=True)
class ToolProposal:
    call_id: str
    alias: str
    arguments: JsonObject = field(repr=False)

    def __post_init__(self) -> None:
        _nonempty(self.call_id, "call ID")
        _nonempty(self.alias, "provider alias")


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass(frozen=True, slots=True)
class Message:
    role: Role
    text: str = field(default="", repr=False)
    proposals: tuple[ToolProposal, ...] = ()
    tool_call_id: str | None = None

    def __post_init__(self) -> None:
        if self.proposals and self.role != Role.ASSISTANT:
            raise ValueError("only assistant messages can contain proposals")
        if self.role == Role.TOOL:
            if self.tool_call_id is None:
                raise ValueError("tool result needs a call ID")
            _nonempty(self.tool_call_id, "tool call ID")
        elif self.tool_call_id is not None:
            raise ValueError("only tool messages can contain a result call ID")


@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    tool_calling: bool
    context_window: int | None = None

    def __post_init__(self) -> None:
        if self.context_window is not None and self.context_window <= 0:
            raise ValueError("context window must be positive")


@dataclass(frozen=True, slots=True)
class InferenceRequest:
    context: OperationContext
    messages: tuple[Message, ...]
    tools: tuple[ProjectedTool, ...] = ()
    options: JsonObject = field(default_factory=JsonObject, repr=False)
    token_budget: int = 1024

    def __post_init__(self) -> None:
        if not self.messages or self.token_budget <= 0:
            raise ValueError("messages and a positive token budget are required")
        aliases = [tool.alias for tool in self.tools]
        if len(set(aliases)) != len(aliases):
            raise ValueError("ambiguous provider alias")
        seen: set[str] = set()
        pending: list[str] = []
        for message in self.messages:
            if message.role == Role.TOOL:
                if not pending or message.tool_call_id != pending[0]:
                    raise ValueError("unpaired or out-of-order tool result")
                pending.pop(0)
                continue
            if pending:
                raise ValueError("missing tool result before next message")
            for proposal in message.proposals:
                if proposal.call_id in seen:
                    raise ValueError("duplicate proposal call ID")
                seen.add(proposal.call_id)
                pending.append(proposal.call_id)
        if pending:
            raise ValueError("incomplete tool call/result history")


@dataclass(frozen=True, slots=True)
class ProviderInputAccounting:
    """Trusted adapter evidence for the exact request; None means unavailable.

    The adapter owns current model/template capability discovery and complete
    serialized-input accounting, not a claim made by the model. A configured
    window alone does not establish effective capacity. Validated at the
    accounting boundary before reserving tokens or generating.
    """

    tool_calling: bool
    context_window: int | None
    input_tokens: int | None


class FinishReason(StrEnum):
    STOP = "stop"
    TOOL_CALLS = "tool_calls"
    LENGTH = "length"
    ERROR = "error"


class FailureKind(StrEnum):
    UNSUPPORTED = "unsupported"
    TIMEOUT = "timeout"
    TRANSPORT = "transport"
    MALFORMED = "malformed"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class TokenUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None

    def __post_init__(self) -> None:
        for count in (self.input_tokens, self.output_tokens):
            if count is not None and count < 0:
                raise ValueError("token usage cannot be negative")


@dataclass(frozen=True, slots=True)
class InferenceResult:
    context: OperationContext
    finish: FinishReason
    text: str = field(default="", repr=False)
    proposals: tuple[ToolProposal, ...] = ()
    usage: TokenUsage | None = None
    failure: FailureKind | None = None

    def __post_init__(self) -> None:
        if (self.finish == FinishReason.ERROR) != (self.failure is not None):
            raise ValueError("error finish and failure kind must agree")
        if (self.finish == FinishReason.TOOL_CALLS) != bool(self.proposals):
            raise ValueError("only a complete tool-call finish may carry proposals")
        ids = [proposal.call_id for proposal in self.proposals]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate result call ID")


@dataclass(frozen=True, slots=True)
class RawToolResult:
    """Untrusted, possibly secret-bearing payload; not model-ready evidence."""

    context: OperationContext
    is_error: bool
    content: tuple[JsonObject, ...] = field(default=(), repr=False)
    structured: JsonObject | None = field(default=None, repr=False)


class ExecutionStatus(StrEnum):
    SUCCESS = "SUCCESS"
    REJECTED = "REJECTED"
    DENIED = "DENIED"
    INVALID = "INVALID"
    TIMEOUT = "TIMEOUT"
    UNAVAILABLE = "UNAVAILABLE"
    UNKNOWN = "UNKNOWN"


class EvidenceLevel(StrEnum):
    NONE = "NONE"
    PROTOCOL = "PROTOCOL"
    APPLICATION = "APPLICATION"


@dataclass(frozen=True, slots=True)
class ExecutionOutcome:
    context: OperationContext
    status: ExecutionStatus
    evidence: EvidenceLevel
    state_changed: bool | None
    cause: FailureKind | None = None

    def __post_init__(self) -> None:
        if self.status in (ExecutionStatus.DENIED, ExecutionStatus.INVALID):
            if self.evidence != EvidenceLevel.NONE or self.state_changed is not False:
                raise ValueError("local refusal cannot claim remote evidence or state change")
        definitive_failure = self.status in (
            ExecutionStatus.REJECTED,
            ExecutionStatus.TIMEOUT,
            ExecutionStatus.UNAVAILABLE,
        )
        if definitive_failure and self.state_changed is not False:
            raise ValueError("definitive failure requires confirmed no effect")
        if self.status == ExecutionStatus.REJECTED and self.evidence == EvidenceLevel.NONE:
            raise ValueError("remote rejection requires evidence")
        if self.status == ExecutionStatus.UNKNOWN and self.state_changed is not None:
            raise ValueError("unknown outcome cannot assert state change or no change")
        if self.status == ExecutionStatus.SUCCESS:
            if self.evidence == EvidenceLevel.NONE:
                raise ValueError("success requires evidence")
            if self.evidence == EvidenceLevel.PROTOCOL and self.state_changed is not None:
                raise ValueError("protocol-only success cannot assert domain effects")
