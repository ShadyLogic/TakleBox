"""Semantic identity and exact preparation response checks, no native inference."""

from dataclasses import replace

import pytest

from taklebox.core.contracts import (
    InferenceRequest,
    JsonMapping,
    JsonObject,
    Message,
    OperationContext,
    ProjectedTool,
    Role,
    ToolProposal,
    ToolRef,
)
from taklebox.providers.worker_identity import (
    RunnerIdentity,
    deadline_ns,
    parse_request,
    semantic_worker,
    serialize_request,
    validate_preparation,
)
from taklebox.providers.worker_wire import (
    FrameError,
    decode_frame,
    encode_frame,
    request_digest,
    ticket_fields,
)


def runner() -> RunnerIdentity:
    value = "a" * 64
    return RunnerIdentity(value, value, value, value, value, value, value, value)


def request() -> InferenceRequest:
    schema = JsonObject('{"type":"object","properties":{"x":{"type":"integer"}}}')
    tool = ProjectedTool("alias", ToolRef("fixture", "lookup", schema.digest()), schema, "é")
    proposal = ToolProposal("pair-1", "alias", JsonObject('{"x":1}'))
    return InferenceRequest(
        OperationContext("run", "correlation", 10.125),
        (
            Message(Role.SYSTEM, "rules"),
            Message(Role.USER, "objective"),
            Message(Role.ASSISTANT, "thought", (proposal,)),
            Message(Role.TOOL, "result", tool_call_id="pair-1"),
        ),
        (tool,),
        JsonObject('{"temperature":0.5,"thinking":false}'),
        2,
    )


def digest(value: InferenceRequest) -> str:
    return request_digest(serialize_request(value))


def test_complete_roundtrip_detached_and_stable() -> None:
    original = request()
    payload = serialize_request(original)
    assert parse_request(payload) == original
    wire = encode_frame({"kind": "prepare", "version": 1, "request": payload})
    decoded = decode_frame(wire)["request"]
    assert isinstance(decoded, dict)
    assert parse_request(decoded) == original
    payload["messages"] = []
    assert digest(original) == digest(request())


def test_exact_deadline_floor_without_float_multiply_roundup() -> None:
    absolute = 0.3
    numerator, denominator = absolute.as_integer_ratio()
    assert deadline_ns(absolute) == numerator * 1_000_000_000 // denominator
    assert deadline_ns(absolute) == 299999999
    assert deadline_ns(10.125) == 10125000000


@pytest.mark.parametrize("absolute", [0.0, -1.0, float("inf"), float("nan"), 1e30, 1e-15])
def test_unrepresentable_deadline_refused(absolute: float) -> None:
    with pytest.raises(FrameError):
        deadline_ns(absolute)


def test_every_semantic_component_changes_identity() -> None:
    original = request()
    system, user, assistant, result = original.messages
    tool = original.tools[0]
    proposal = assistant.proposals[0]
    variants = (
        replace(original, context=replace(original.context, run_id="other")),
        replace(original, context=replace(original.context, correlation_id="other")),
        replace(original, context=replace(original.context, deadline=10.126)),
        replace(original, messages=(replace(system, text="other"), user, assistant, result)),
        replace(original, messages=(system, replace(user, text="other"), assistant, result)),
        replace(original, messages=(user, system, assistant, result)),
        replace(original, messages=(system, user, replace(assistant, text="other"), result)),
        replace(original, messages=(system, user, assistant, replace(result, text="other"))),
        replace(
            original,
            messages=(
                system,
                user,
                replace(assistant, proposals=(replace(proposal, arguments=JsonObject('{"x":2}')),)),
                result,
            ),
        ),
        replace(
            original,
            messages=(
                system,
                user,
                replace(assistant, proposals=(replace(proposal, call_id="pair-2"),)),
                replace(result, tool_call_id="pair-2"),
            ),
        ),
        replace(original, tools=(replace(tool, alias="different"),)),
        replace(original, tools=(replace(tool, description="different"),)),
        replace(original, tools=(replace(tool, schema=JsonObject('{"type":"string"}')),)),
        replace(original, tools=(replace(tool, ref=replace(tool.ref, server_id="other")),)),
        replace(original, tools=(replace(tool, ref=replace(tool.ref, name="other")),)),
        replace(original, tools=(replace(tool, ref=replace(tool.ref, schema_digest="b" * 64)),)),
        replace(original, options=JsonObject('{"temperature":0.6,"thinking":false}')),
        replace(original, token_budget=3),
    )
    assert all(digest(variant) != digest(original) for variant in variants)


def test_runner_identity_binds_all_artifacts_and_incarnation() -> None:
    original = runner()
    other = "b" * 64
    variants = (
        replace(original, incarnation=other),
        replace(original, binary=other),
        replace(original, model=other),
        replace(original, context=other),
        replace(original, template=other),
        replace(original, tokenizer=other),
        replace(original, parser=other),
        replace(original, options=other),
    )
    assert all(variant.digest() != original.digest() for variant in variants)
    with pytest.raises(FrameError):
        replace(original, incarnation="bad").digest()


def test_malformed_semantic_fields_fail_closed() -> None:
    original = request()
    payload = serialize_request(original)
    payload["output_reserve"] = True
    with pytest.raises(FrameError):
        parse_request(payload)
    payload = serialize_request(original)
    payload["extra"] = "not allowed"
    with pytest.raises(FrameError):
        parse_request(payload)
    payload = serialize_request(original)
    context = payload["context"]
    assert isinstance(context, dict)
    context["deadline_ns"] = deadline_ns(original.context.deadline) + 1
    with pytest.raises(FrameError):
        parse_request(payload)
    payload = serialize_request(original)
    messages = payload["messages"]
    assert isinstance(messages, list)
    messages.pop()
    with pytest.raises(FrameError):
        parse_request(payload)


def test_exact_worker_receipt_and_overflow_binding() -> None:
    identity = runner().digest()
    original = request()
    absolute = deadline_ns(original.context.deadline)

    def render(value: InferenceRequest) -> tuple[int, ...]:
        return tuple(map(ord, value.messages[1].text))

    def evaluate(*args: object) -> tuple[int, ...]:
        pytest.fail("preparation must not evaluate")

    worker = semantic_worker(runner(), original.context, 12, 2, render, evaluate, clock=lambda: 1)

    def prepare(value: InferenceRequest) -> JsonMapping:
        frame = encode_frame({"kind": "prepare", "version": 1, "request": serialize_request(value)})
        return decode_frame(worker.handle(frame))

    response = prepare(original)
    ticket = validate_preparation(response, original, identity, 12, 1)
    assert ticket is not None
    assert ticket.input_tokens == len("objective")
    assert ticket.request_digest == digest(original)
    for mismatch in (
        replace(ticket, runner_digest="b" * 64),
        replace(ticket, request_digest="b" * 64),
        replace(ticket, deadline_ns=absolute + 1),
        replace(ticket, sequence=2),
        replace(ticket, window=13),
        replace(ticket, output_reserve=1),
    ):
        bad: JsonMapping = {"kind": "prepared", "version": 1, "ticket": ticket_fields(mismatch)}
        with pytest.raises(FrameError):
            validate_preparation(bad, original, identity, 12, 1)

    longer = replace(
        original,
        messages=(original.messages[0], Message(Role.USER, "x" * 11), *original.messages[2:]),
    )
    overflow = prepare(longer)
    assert validate_preparation(overflow, longer, identity, 12, 2) is None
    with pytest.raises(FrameError):
        validate_preparation(overflow, original, identity, 12, 2)
    with pytest.raises(FrameError):
        validate_preparation(response, original, identity, 12, 2)

    replacement = prepare(original)
    latest = validate_preparation(replacement, original, identity, 12, 3)
    assert latest is not None
    assert latest.deadline_ns == absolute
    with pytest.raises(FrameError):
        worker.handle(
            encode_frame({"kind": "consume", "version": 1, "ticket": ticket_fields(ticket)})
        )


@pytest.mark.parametrize("changed", ["run", "correlation", "deadline", "reserve"])
def test_worker_rejects_wrong_turn_before_renderer(changed: str) -> None:
    original = request()
    variants = {
        "run": replace(original, context=replace(original.context, run_id="other")),
        "correlation": replace(original, context=replace(original.context, correlation_id="other")),
        "deadline": replace(original, context=replace(original.context, deadline=10.126)),
        "reserve": replace(original, token_budget=3),
    }

    def render(value: InferenceRequest) -> tuple[int, ...]:
        pytest.fail("wrong turn reached renderer")

    def evaluate(*args: object) -> tuple[int, ...]:
        pytest.fail("wrong turn reached evaluator")

    worker = semantic_worker(runner(), original.context, 12, 2, render, evaluate, clock=lambda: 1)
    frame = encode_frame(
        {"kind": "prepare", "version": 1, "request": serialize_request(variants[changed])}
    )
    with pytest.raises(FrameError):
        worker.handle(frame)
    with pytest.raises(FrameError):
        worker.handle(
            encode_frame({"kind": "prepare", "version": 1, "request": serialize_request(original)})
        )
