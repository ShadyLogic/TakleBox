"""Trusted local application classifiers; never grant authority or dispatch."""

from collections.abc import Callable
from dataclasses import dataclass, field

from taklebox.core.capture import MAX_STRUCTURED_BYTES, CapturePlan, stage_capture
from taklebox.core.contracts import (
    EvidenceLevel,
    ExecutionOutcome,
    ExecutionStatus,
    JsonObject,
    OperationContext,
    RawToolResult,
    ToolRef,
)
from taklebox.core.policy import ActionEffect, EffectiveAction, PolicySnapshot
from taklebox.core.registry import ToolRegistry
from taklebox.core.secret_store import SecretStore, SecretValue
from taklebox.core.state import Fact, StateDelta, StateScope, StateSnapshot
from taklebox.core.validation import project_flat_schema


class ApplicationError(ValueError):
    """Fixed diagnostic for absent, contradictory or unsupported evidence."""


@dataclass(frozen=True, slots=True)
class ApplicationObservation:
    """Trusted deterministic classifier output; references can only come from capture."""

    outcome: ExecutionOutcome
    facts: tuple[Fact, ...] = ()


type Classifier = Callable[[EffectiveAction, RawToolResult], ApplicationObservation]


@dataclass(frozen=True, slots=True)
class ApplicationContract:
    """Exact operator-owned classifier binding, including integration version."""

    scope: StateScope
    ref: ToolRef
    integration_version: str
    classify: Classifier = field(repr=False)
    capture: CapturePlan | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if (
            not isinstance(self.scope, StateScope)
            or not isinstance(self.ref, ToolRef)
            or self.ref.server_id != self.scope.server_id
            or not isinstance(self.integration_version, str)
            or not self.integration_version.strip()
            or len(self.integration_version) > 1024
            or not callable(self.classify)
        ):
            raise ApplicationError("invalid application contract")
        if self.capture is not None:
            if (
                not isinstance(self.capture, CapturePlan)
                or self.capture.source_ref != self.ref
                or not self.scope.contains(self.capture.target_scope)
            ):
                raise ApplicationError("invalid application capture contract")

    def check_capture(
        self, policy: PolicySnapshot, registry: ToolRegistry, store: SecretStore | None
    ) -> None:
        """Capture cannot create authority for an ungranted or incompatible use."""
        if policy.scope.integration_version != self.integration_version:
            raise ApplicationError("stale application contract")
        if self.capture is None:
            return
        target = self.capture.target_scope
        if store is None:
            raise ApplicationError("capture store required")
        if not any(
            grant.ref == target.ref
            and grant.destination == target.destination
            and grant.effect != ActionEffect.DESTRUCTIVE
            and target.field_name in grant.managed_fields
            for grant in policy.grants
        ):
            raise ApplicationError("capture target not granted")
        (projected,) = registry.project((target.ref,))
        schema = project_flat_schema(registry.resolve(projected.alias).effective_schema)
        properties = schema.to_mapping().get("properties")
        if not isinstance(properties, dict):
            raise ApplicationError("invalid capture target schema")
        prop = properties.get(target.field_name)
        if not isinstance(prop, dict) or prop.get("type") != "string":
            raise ApplicationError("invalid capture target field")

    def observe(
        self,
        action: EffectiveAction,
        context: OperationContext,
        raw: RawToolResult,
        snapshot: StateSnapshot,
        store: SecretStore | None,
        *,
        known_values: tuple[SecretValue, ...] = (),
    ) -> tuple[ExecutionOutcome, StateDelta, JsonObject]:
        """Classify independently, then stage only verified captures and typed facts."""
        if (
            action.ref != self.ref
            or snapshot.scope != self.scope
            or action.scope.agent_id != self.scope.agent_id
            or action.destination != self.scope.destination
            or action.scope.integration_version != self.integration_version
            or action.scope.state_version != str(snapshot.version)
            or action.scope.run_id != context.run_id
            or raw.context != context
            or type(raw.is_error) is not bool
            or raw.structured is None
            or len(raw.structured.text) > MAX_STRUCTURED_BYTES
        ):
            raise ApplicationError("application evidence unavailable")
        observation = self.classify(action, raw)
        if not isinstance(observation, ApplicationObservation):
            raise ApplicationError("invalid application observation")
        outcome = observation.outcome
        if (
            not isinstance(outcome, ExecutionOutcome)
            or outcome.context != context
            or outcome.evidence != EvidenceLevel.APPLICATION
            or type(outcome.state_changed) is not bool
            or outcome.cause is not None
            or outcome.status not in (ExecutionStatus.SUCCESS, ExecutionStatus.REJECTED)
            or (outcome.status == ExecutionStatus.SUCCESS and raw.is_error)
        ):
            raise ApplicationError("unverified application outcome")
        delta = StateDelta(observation.facts)
        selected = JsonObject()
        if outcome.status == ExecutionStatus.REJECTED:
            if outcome.state_changed is not False or not delta.empty:
                raise ApplicationError("contradictory rejection")
            return outcome, delta, selected
        if self.capture is not None:
            if store is None or outcome.state_changed is not True:
                raise ApplicationError("capture lacks verified state change")
            pending = stage_capture(
                self.capture, action, context, raw, outcome, store, known_values=known_values
            )
            delta = StateDelta(observation.facts, (pending.reference,))
            # No unrelated secret resolution for redaction. Suppress data when
            # prior committed references exist in this scope.
            if not snapshot.references:
                selected = pending.selected
        if outcome.state_changed != (not delta.empty):
            raise ApplicationError("verified change and delta must agree")
        return outcome, delta, selected
