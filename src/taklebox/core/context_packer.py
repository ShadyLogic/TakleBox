"""Pure bounded context packing; no provider, storage or authorization ports."""

from dataclasses import dataclass, field

from taklebox.core.contracts import (
    ExecutionStatus,
    JsonMapping,
    JsonObject,
    JsonValue,
    Message,
    ProjectedTool,
    Role,
    ToolProposal,
)
from taklebox.core.registry import MAX_TOOLS
from taklebox.core.state import MAX_STATE_FIELDS, MAX_STATE_VERSION, StateScope, StateSnapshot

MAX_CONTEXT_BYTES = 1048576
MAX_PACK_INPUT_BYTES = 4 * MAX_CONTEXT_BYTES
MAX_MANDATORY_MESSAGES = 32
MAX_HISTORY_PAIRS = 100
_EMPTY_BYTES = len('{"messages":[],"tools":[]}')


class ContextError(ValueError):
    """Fixed diagnostic; never includes message content."""


def _text(value: str) -> None:
    if not isinstance(value, str) or len(value) > MAX_CONTEXT_BYTES:
        raise ContextError("context field exceeds limit")
    try:
        if len(value.encode("utf-8")) > MAX_CONTEXT_BYTES:
            raise ContextError("context field exceeds limit")
    except UnicodeError:
        raise ContextError("invalid context text") from None


def _json(value: JsonObject) -> JsonMapping:
    if not isinstance(value, JsonObject) or len(value.text) > MAX_CONTEXT_BYTES:
        raise ContextError("context JSON exceeds limit")
    return value.to_mapping()


def _message_size(message: Message) -> int:
    _text(message.text)
    if message.tool_call_id is not None:
        _text(message.tool_call_id)
    proposals: list[JsonValue] = []
    for proposal in message.proposals:
        _text(proposal.call_id)
        _text(proposal.alias)
        proposals.append(
            {
                "id": proposal.call_id,
                "alias": proposal.alias,
                "arguments": _json(proposal.arguments),
            }
        )
    record = JsonObject.from_mapping(
        {
            "role": message.role.value,
            "text": message.text,
            "tool_call_id": message.tool_call_id,
            "proposals": proposals,
        }
    )
    return len(record.text)


def _tool_size(tool: ProjectedTool) -> int:
    _text(tool.alias)
    _text(tool.description)
    record = JsonObject.from_mapping(
        {
            "alias": tool.alias,
            "schema": _json(tool.schema),
            "description": tool.description,
        }
    )
    return len(record.text)


def _input_limit(size: int) -> None:
    if size > MAX_PACK_INPUT_BYTES:
        raise ContextError("context source exceeds limit")


@dataclass(frozen=True, slots=True)
class ContextPair:
    """Complete serial tool exchange, with trusted source and classified status."""

    source: int
    assistant: Message = field(repr=False)
    result: Message = field(repr=False)
    status: ExecutionStatus

    def __post_init__(self) -> None:
        if (
            type(self.source) is not int
            or not 1 <= self.source <= MAX_STATE_VERSION
            or not isinstance(self.status, ExecutionStatus)
            or not isinstance(self.assistant, Message)
            or not isinstance(self.result, Message)
            or not isinstance(self.assistant.role, Role)
            or not isinstance(self.result.role, Role)
            or self.assistant.role != Role.ASSISTANT
            or self.result.role != Role.TOOL
            or not isinstance(self.assistant.proposals, tuple)
            or len(self.assistant.proposals) != 1
            or not isinstance(self.assistant.proposals[0], ToolProposal)
            or not isinstance(self.result.proposals, tuple)
            or self.result.proposals
            or self.assistant.tool_call_id is not None
            or self.result.tool_call_id != self.assistant.proposals[0].call_id
        ):
            raise ContextError("invalid context pair")
        _text(self.assistant.proposals[0].call_id)
        if not self.assistant.proposals[0].call_id.strip():
            raise ContextError("invalid context pair identity")


@dataclass(frozen=True, slots=True)
class PackedContext:
    """Ephemeral request material and bounded omission provenance, not policy."""

    messages: tuple[Message, ...] = field(repr=False)
    tools: tuple[ProjectedTool, ...] = field(repr=False)
    retained_sources: tuple[int, ...]
    omitted_sources: tuple[int, ...]
    context_bytes: int


def project_verified_state(
    snapshot: StateSnapshot,
    scope: StateScope,
    allowed_facts: tuple[str, ...],
) -> Message:
    """Project only explicitly selected typed facts; never traverse references."""
    if (
        not isinstance(snapshot, StateSnapshot)
        or not isinstance(scope, StateScope)
        or snapshot.scope != scope
        or not isinstance(allowed_facts, tuple)
        or len(allowed_facts) > MAX_STATE_FIELDS
    ):
        raise ContextError("invalid context state projection")
    for name in allowed_facts:
        _text(name)
        if not name.strip() or len(name) > 1024:
            raise ContextError("invalid context fact selection")
    selected = set(allowed_facts)
    if len(selected) != len(allowed_facts):
        raise ContextError("duplicate context fact selection")
    facts: list[JsonValue] = []
    size = 0
    for item in sorted(snapshot.facts, key=lambda entry: entry.fact.name):
        if item.fact.name not in selected:
            continue
        _text(item.source.run_id)
        _text(item.source.action_id)
        record: JsonMapping = {
            "name": item.fact.name,
            "value": item.fact.value,
            "source": {"run": item.source.run_id, "action": item.source.action_id},
        }
        size += len(JsonObject.from_mapping(record).text)
        if size > MAX_CONTEXT_BYTES:
            raise ContextError("context state projection exceeds limit")
        facts.append(record)
    payload = JsonObject.from_mapping(
        {
            "kind": "verified_state",
            "authority": "data_only",
            "version": snapshot.version,
            "facts": facts,
        }
    )
    _text(payload.text)
    return Message(Role.USER, payload.text)


def pack_context(
    mandatory: tuple[Message, ...],
    tools: tuple[ProjectedTool, ...],
    history: tuple[ContextPair, ...],
    *,
    max_bytes: int,
) -> PackedContext:
    """Keep mandatory material, failures and latest pair; then newest optional suffix.

    The independent byte measure matches the canonical synthetic context
    representation. It is not a provider token bound or wire-size assertion.
    Source IDs are trusted runtime ordinals, not raw model call IDs. The caller
    owns the bounded history and must supply the actual classified status.
    """
    if (
        type(max_bytes) is not int
        or not 1 <= max_bytes <= MAX_CONTEXT_BYTES
        or not isinstance(mandatory, tuple)
        or not 1 <= len(mandatory) <= MAX_MANDATORY_MESSAGES
        or not isinstance(tools, tuple)
        or len(tools) > MAX_TOOLS
        or not isinstance(history, tuple)
        or len(history) > MAX_HISTORY_PAIRS
    ):
        raise ContextError("invalid context bounds")
    size = _EMPTY_BYTES + len(mandatory) - 1 + max(0, len(tools) - 1)
    for message in mandatory:
        if (
            not isinstance(message, Message)
            or not isinstance(message.role, Role)
            or message.role not in (Role.SYSTEM, Role.USER)
            or not isinstance(message.proposals, tuple)
            or message.proposals
            or message.tool_call_id is not None
        ):
            raise ContextError("invalid mandatory context")
        size += _message_size(message)
        _input_limit(size)
    if not any(message.role == Role.USER for message in mandatory):
        raise ContextError("missing user objective")
    aliases: set[str] = set()
    for tool in tools:
        if not isinstance(tool, ProjectedTool):
            raise ContextError("invalid projected tool")
        size += _tool_size(tool)
        _input_limit(size)
        if tool.alias in aliases:
            raise ContextError("duplicate projected tool alias")
        aliases.add(tool.alias)
    required_size = size
    pair_sizes: list[int] = []
    keep: set[int] = set()
    seen_calls: set[str] = set()
    previous = 0
    for index, pair in enumerate(history):
        if not isinstance(pair, ContextPair) or pair.source <= previous:
            raise ContextError("invalid context history order")
        previous = pair.source
        call_id = pair.assistant.proposals[0].call_id
        if call_id in seen_calls:
            raise ContextError("duplicate context call identity")
        seen_calls.add(call_id)
        pair_size = _message_size(pair.assistant) + _message_size(pair.result) + 2
        pair_sizes.append(pair_size)
        size += pair_size
        _input_limit(size)
        if pair.status != ExecutionStatus.SUCCESS or index == len(history) - 1:
            keep.add(index)
            required_size += pair_size
    if required_size > max_bytes:
        raise ContextError("mandatory context exceeds limit")
    used = required_size
    for index in range(len(history) - 1, -1, -1):
        if index in keep:
            continue
        if used + pair_sizes[index] > max_bytes:
            break
        keep.add(index)
        used += pair_sizes[index]
    messages = list(mandatory)
    retained: list[int] = []
    omitted: list[int] = []
    for index, pair in enumerate(history):
        if index in keep:
            messages.extend((pair.assistant, pair.result))
            retained.append(pair.source)
        else:
            omitted.append(pair.source)
    return PackedContext(tuple(messages), tools, tuple(retained), tuple(omitted), used)
