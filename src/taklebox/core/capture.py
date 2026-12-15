"""Trusted synthetic capture and result projection; no dispatch or state publication."""

import base64
import json
from dataclasses import dataclass, field
from urllib.parse import quote, quote_plus

from taklebox.core.contracts import (
    EvidenceLevel,
    ExecutionOutcome,
    ExecutionStatus,
    JsonMapping,
    JsonObject,
    OperationContext,
    RawToolResult,
    ToolRef,
)
from taklebox.core.credentials import SecretRef, SecretScope
from taklebox.core.policy import EffectiveAction
from taklebox.core.secret_store import SecretStore, SecretValue
from taklebox.core.validation import SchemaError, project_flat_schema, validate_arguments

MAX_STRUCTURED_BYTES = 65536
MAX_RESULT_FIELDS = 64
MAX_KNOWN_VALUES = 64


class CaptureError(ValueError):
    """Fixed diagnostic; never include raw result or backend exception text."""


def _identity(value: str) -> None:
    if not isinstance(value, str) or not value.strip() or len(value) > 1024:
        raise CaptureError("invalid capture identity")


def _forms(secret: SecretValue) -> set[str]:
    value = secret.value
    encoded = value.encode("utf-8")
    standard = base64.b64encode(encoded).decode("ascii")
    urlsafe = base64.urlsafe_b64encode(encoded).decode("ascii")
    return {
        value,
        json.dumps(value, ensure_ascii=True)[1:-1],
        json.dumps(value, ensure_ascii=False)[1:-1],
        quote(value, safe=""),
        quote_plus(value, safe=""),
        standard,
        standard.rstrip("="),
        urlsafe,
        urlsafe.rstrip("="),
        encoded.hex(),
        encoded.hex().upper(),
    }


def sanitize_result(
    structured: JsonObject,
    schema: JsonObject,
    *,
    known_values: tuple[SecretValue, ...] = (),
) -> JsonObject:
    """Allowlist scalar fields, deny known credential echoes instead of forwarding them."""
    if (
        not isinstance(structured, JsonObject)
        or not isinstance(schema, JsonObject)
        or len(structured.text) > MAX_STRUCTURED_BYTES
        or not isinstance(known_values, tuple)
        or len(known_values) > MAX_KNOWN_VALUES
        or any(not isinstance(value, SecretValue) for value in known_values)
    ):
        raise CaptureError("invalid result projection input")
    try:
        shape = project_flat_schema(schema).to_mapping()
    except SchemaError:
        raise CaptureError("unsupported result projection") from None
    properties = shape.get("properties")
    if not isinstance(properties, dict) or len(properties) > MAX_RESULT_FIELDS:
        raise CaptureError("invalid result projection fields")
    if any(not name.strip() or len(name) > 1024 for name in properties):
        raise CaptureError("invalid result projection field")
    data = structured.to_mapping()
    selected: JsonMapping = {name: data[name] for name in properties if name in data}
    projected = JsonObject.from_mapping(selected)
    if not validate_arguments(projected, schema):
        raise CaptureError("invalid selected result")
    surfaces = [projected.text, *selected]
    surfaces.extend(value for value in selected.values() if isinstance(value, str))
    for secret in known_values:
        if any(form and form in surface for form in _forms(secret) for surface in surfaces):
            raise CaptureError("unsafe selected result")
    return projected


@dataclass(frozen=True, slots=True)
class CapturePlan:
    """Locally reviewed binding from one source field to one exact permitted use."""

    source_ref: ToolRef
    source_field: str
    target_scope: SecretScope
    result_schema: JsonObject = field(repr=False)

    def __post_init__(self) -> None:
        _identity(self.source_field)
        if (
            not isinstance(self.source_ref, ToolRef)
            or not isinstance(self.target_scope, SecretScope)
            or self.source_ref.server_id != self.target_scope.ref.server_id
            or not isinstance(self.result_schema, JsonObject)
        ):
            raise CaptureError("invalid capture binding")
        try:
            shape = project_flat_schema(self.result_schema).to_mapping()
        except SchemaError:
            raise CaptureError("unsupported result projection") from None
        properties = shape.get("properties")
        if (
            not isinstance(properties, dict)
            or self.source_field in properties
            or len(properties) > MAX_RESULT_FIELDS
        ):
            raise CaptureError("invalid capture result projection")


@dataclass(frozen=True, slots=True)
class PendingCapture:
    """Staged reference and sanitized data; not committed state or authority."""

    reference: SecretRef = field(repr=False)
    selected: JsonObject = field(repr=False)


def stage_capture(
    plan: CapturePlan,
    action: EffectiveAction,
    expected_context: OperationContext,
    raw: RawToolResult,
    outcome: ExecutionOutcome,
    store: SecretStore,
    *,
    known_values: tuple[SecretValue, ...] = (),
) -> PendingCapture:
    """Only the trusted executor may stage after verified application success."""
    if (
        not isinstance(plan, CapturePlan)
        or not isinstance(action, EffectiveAction)
        or not isinstance(expected_context, OperationContext)
        or not isinstance(raw, RawToolResult)
        or not isinstance(outcome, ExecutionOutcome)
        or action.ref != plan.source_ref
        or action.scope.agent_id != plan.target_scope.agent_id
        or action.destination != plan.target_scope.destination
        or action.scope.run_id != expected_context.run_id
        or raw.context != expected_context
        or outcome.context != expected_context
        or raw.is_error is not False
        or outcome.status != ExecutionStatus.SUCCESS
        or outcome.evidence != EvidenceLevel.APPLICATION
        or raw.structured is None
        or len(raw.structured.text) > MAX_STRUCTURED_BYTES
        or not isinstance(known_values, tuple)
        or len(known_values) >= MAX_KNOWN_VALUES
    ):
        raise CaptureError("capture prerequisites not established")
    value = raw.structured.to_mapping().get(plan.source_field)
    if not isinstance(value, str):
        raise CaptureError("invalid capture field")
    try:
        secret = SecretValue(value)
    except ValueError:
        raise CaptureError("invalid capture value") from None
    selected = sanitize_result(
        raw.structured, plan.result_schema, known_values=(*known_values, secret)
    )
    # No store mutation if extraction or result projection fails. No overwrite or retry.
    try:
        reference = store.put(plan.target_scope, secret)
        if (
            isinstance(reference, SecretRef)
            and reference.scope == plan.target_scope
            and store.current(plan.target_scope) == reference
        ):
            return PendingCapture(reference, selected)
    except Exception:
        pass
    # A backend may have committed before failure. Caller must treat it as pending/UNKNOWN.
    raise CaptureError("capture storage unconfirmed")
