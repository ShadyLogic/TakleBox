"""Private semantic request and runner binding; no model renderer or provider."""

import math
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from taklebox.core.contracts import (
    CONTRACT_VERSION,
    InferenceRequest,
    JsonMapping,
    JsonObject,
    JsonValue,
    Message,
    OperationContext,
    ProjectedTool,
    Role,
    ToolProposal,
    ToolRef,
)
from taklebox.providers.worker_admission import (
    MAX_PREPARATIONS,
    MAX_RESERVE,
    MAX_WINDOW,
    AdmissionTicket,
)
from taklebox.providers.worker_boundary import WorkerBoundary
from taklebox.providers.worker_wire import (
    VERSION,
    FrameError,
    canonical_body,
    encode_frame,
    parse_ticket,
    request_digest,
)


def _digest(value: str) -> bool:
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


@dataclass(frozen=True, slots=True)
class RunnerIdentity:
    """Reviewed artifact/config digests and a fresh owner-assigned incarnation.

    These labels are not attestation; the owner must verify the actual artifacts
    and compute the digests, never accept them as claims from model output.
    """

    incarnation: str = field(repr=False)
    binary: str
    model: str
    context: str
    template: str
    tokenizer: str
    parser: str
    options: str

    def digest(self) -> str:
        fields = {
            "incarnation": self.incarnation,
            "binary": self.binary,
            "model": self.model,
            "context": self.context,
            "template": self.template,
            "tokenizer": self.tokenizer,
            "parser": self.parser,
            "options": self.options,
        }
        if not all(_digest(value) for value in fields.values()):
            raise FrameError()
        runner: JsonMapping = dict(fields)
        return request_digest({"identity_version": 1, "runner": runner})


def deadline_ns(deadline: float) -> int:
    """Floor the exact binary float to ns; does not prove shared clock domain."""
    if type(deadline) is not float or not math.isfinite(deadline) or deadline <= 0:
        raise FrameError()
    numerator, denominator = deadline.as_integer_ratio()
    result = numerator * 1_000_000_000 // denominator
    if not 0 < result < 2**63:
        raise FrameError()
    return result


def _text(value: JsonValue) -> str:
    if type(value) is not str:
        raise FrameError()
    return value


def _integer(value: JsonValue) -> int:
    if type(value) is not int:
        raise FrameError()
    return value


def _object(value: JsonValue) -> JsonMapping:
    if not isinstance(value, dict):
        raise FrameError()
    return value


def _array(value: JsonValue) -> list[JsonValue]:
    if not isinstance(value, list):
        raise FrameError()
    return value


def _fields(value: JsonValue, keys: set[str]) -> JsonMapping:
    obj = _object(value)
    if set(obj) != keys:
        raise FrameError()
    return obj


def _proposal(proposal: ToolProposal) -> JsonMapping:
    return {
        "call_id": proposal.call_id,
        "alias": proposal.alias,
        "arguments": proposal.arguments.to_mapping(),
    }


def _message(message: Message) -> JsonMapping:
    proposals: list[JsonValue] = [_proposal(item) for item in message.proposals]
    return {
        "role": message.role.value,
        "text": message.text,
        "proposals": proposals,
        "tool_call_id": message.tool_call_id,
    }


def _tool(tool: ProjectedTool) -> JsonMapping:
    return {
        "alias": tool.alias,
        "ref": {
            "server_id": tool.ref.server_id,
            "name": tool.ref.name,
            "schema_digest": tool.ref.schema_digest,
        },
        "schema": tool.schema.to_mapping(),
        "description": tool.description,
    }


def _serialize(request: InferenceRequest) -> JsonMapping:
    context = request.context
    if (
        type(context.version) is not int
        or context.version != CONTRACT_VERSION
        or type(request.token_budget) is not int
        or not 1 <= request.token_budget <= MAX_RESERVE
    ):
        raise FrameError()
    messages: list[JsonValue] = [_message(message) for message in request.messages]
    tools: list[JsonValue] = [_tool(tool) for tool in request.tools]
    return {
        "semantic_version": 1,
        "context": {
            "contract_version": context.version,
            "run_id": context.run_id,
            "correlation_id": context.correlation_id,
            "deadline_hex": context.deadline.hex(),
            "deadline_ns": deadline_ns(context.deadline),
        },
        "messages": messages,
        "tools": tools,
        "options": request.options.to_mapping(),
        "output_reserve": request.token_budget,
    }


def _read_proposal(value: JsonValue) -> ToolProposal:
    obj = _fields(value, {"call_id", "alias", "arguments"})
    return ToolProposal(
        _text(obj["call_id"]),
        _text(obj["alias"]),
        JsonObject.from_mapping(_object(obj["arguments"])),
    )


def _read_message(value: JsonValue) -> Message:
    obj = _fields(value, {"role", "text", "proposals", "tool_call_id"})
    call_id = obj["tool_call_id"]
    return Message(
        Role(_text(obj["role"])),
        _text(obj["text"]),
        tuple(_read_proposal(item) for item in _array(obj["proposals"])),
        None if call_id is None else _text(call_id),
    )


def _read_tool(value: JsonValue) -> ProjectedTool:
    obj = _fields(value, {"alias", "ref", "schema", "description"})
    ref = _fields(obj["ref"], {"server_id", "name", "schema_digest"})
    return ProjectedTool(
        _text(obj["alias"]),
        ToolRef(_text(ref["server_id"]), _text(ref["name"]), _text(ref["schema_digest"])),
        JsonObject.from_mapping(_object(obj["schema"])),
        _text(obj["description"]),
    )


def parse_request(value: JsonMapping) -> InferenceRequest:
    """Reconstruct a typed request, reject extra fields and alternate encodings."""
    try:
        raw = canonical_body(value)
        obj = _fields(
            value, {"semantic_version", "context", "messages", "tools", "options", "output_reserve"}
        )
        if _integer(obj["semantic_version"]) != 1:
            raise FrameError()
        context = _fields(
            obj["context"],
            {"contract_version", "run_id", "correlation_id", "deadline_hex", "deadline_ns"},
        )
        absolute = float.fromhex(_text(context["deadline_hex"]))
        if _integer(context["deadline_ns"]) != deadline_ns(absolute):
            raise FrameError()
        request = InferenceRequest(
            OperationContext(
                _text(context["run_id"]),
                _text(context["correlation_id"]),
                absolute,
                _integer(context["contract_version"]),
            ),
            tuple(_read_message(item) for item in _array(obj["messages"])),
            tuple(_read_tool(item) for item in _array(obj["tools"])),
            JsonObject.from_mapping(_object(obj["options"])),
            _integer(obj["output_reserve"]),
        )
        if canonical_body(_serialize(request)) != raw:
            raise FrameError()
        return request
    except (ValueError, TypeError, AttributeError, OverflowError, RecursionError):
        raise FrameError() from None


def serialize_request(request: InferenceRequest) -> JsonMapping:
    """Full contract snapshot, detached from caller-owned mutable JSON copies."""
    try:
        result = _serialize(request)
        parse_request(result)
        # Bound the entire envelope, not only the nested request.
        encode_frame({"version": VERSION, "kind": "prepare", "request": result})
        return result
    except (ValueError, TypeError, AttributeError, OverflowError, RecursionError):
        raise FrameError() from None


def validate_preparation(
    response: JsonMapping,
    request: InferenceRequest,
    runner_digest: str,
    window: int,
    sequence: int,
) -> AdmissionTicket | None:
    """Check one reply to a trusted outstanding prepare; None is full overflow.

    The caller owns sequence accounting, the immutable original request and
    serial transport. Overflow has no consumable receipt. No model authority,
    no admission, and no clock-domain attestation is conferred here.
    """
    if (
        not _digest(runner_digest)
        or type(window) is not int
        or not 1 <= window <= MAX_WINDOW
        or type(sequence) is not int
        or not 1 <= sequence <= MAX_PREPARATIONS
    ):
        raise FrameError()
    encode_frame(response)
    digest = request_digest(serialize_request(request))
    reserve = request.token_budget
    if not reserve < window:
        raise FrameError()
    if response["kind"] == "overflow":
        if (
            response["request_digest"] != digest
            or response["window"] != window
            or response["output_reserve"] != reserve
        ):
            raise FrameError()
        return None
    if response["kind"] != "prepared":
        raise FrameError()
    ticket = parse_ticket(response["ticket"])
    if (
        ticket.runner_digest != runner_digest
        or ticket.request_digest != digest
        or ticket.window != window
        or ticket.output_reserve != reserve
        or ticket.sequence != sequence
        or ticket.deadline_ns != deadline_ns(request.context.deadline)
    ):
        raise FrameError()
    return ticket


def semantic_worker(
    identity: RunnerIdentity,
    context: OperationContext,
    window: int,
    reserve: int,
    render: Callable[[InferenceRequest], tuple[int, ...]],
    evaluate: Callable[[tuple[int, ...], int, Callable[[], bool]], tuple[int, ...]],
    *,
    clock: Callable[[], int] = time.monotonic_ns,
) -> WorkerBoundary:
    """Bind a one-turn fixture to a trusted context before rendering anything."""
    absolute = deadline_ns(context.deadline)
    if type(context.version) is not int or context.version != CONTRACT_VERSION:
        raise FrameError()

    def checked_render(payload: JsonMapping) -> tuple[int, ...]:
        request = parse_request(payload)
        if request.context != context or request.token_budget != reserve:
            raise FrameError()
        return render(request)

    return WorkerBoundary(
        identity.digest(), absolute, window, reserve, checked_render, evaluate, clock=clock
    )
