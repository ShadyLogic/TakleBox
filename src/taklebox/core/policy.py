"""Immutable synthetic action identity and deny-by-default policy; no dispatch."""

from dataclasses import dataclass, field
from enum import StrEnum

from taklebox.core.contracts import JsonMapping, JsonObject, JsonValue, ToolProposal, ToolRef
from taklebox.core.credentials import (
    MAX_MANAGED_FIELDS,
    ManagedProjection,
    SecretRef,
    SecretScope,
)
from taklebox.core.registry import MAX_TOOLS, RegistryError, ToolRegistry
from taklebox.core.secret_store import SecretStore
from taklebox.core.validation import validate_arguments

POLICY_VERSION = 1
REFERENCE_ACTION_VERSION = 2


class PolicyError(ValueError):
    """Sanitized preparation or policy configuration failure."""


class ActionEffect(StrEnum):
    """Trusted local classification, independent of MCP advisory metadata."""

    READ_ONLY = "read_only"
    MUTATION = "mutation"
    PUBLIC_WRITE = "public_write"
    UNKNOWN = "unknown"
    DESTRUCTIVE = "destructive"


class Decision(StrEnum):
    DENY = "deny"
    ALLOW = "allow"
    APPROVAL_REQUIRED = "approval_required"


class Reason(StrEnum):
    STALE_CONTEXT = "stale_context"
    NO_GRANT = "no_grant"
    EFFECT_MISMATCH = "effect_mismatch"
    DESTRUCTIVE = "destructive"
    INVALID_ARGUMENTS = "invalid_arguments"
    SECRET_BINDING = "secret_binding"
    TRUSTED_READ = "trusted_read"
    APPROVAL_NEEDED = "approval_needed"


@dataclass(frozen=True, slots=True)
class PolicyVerdict:
    decision: Decision
    reason: Reason


def _identity(value: str) -> None:
    if not isinstance(value, str) or not value.strip() or len(value) > 1024:
        raise PolicyError("invalid action identity or version")


def _digest(value: str) -> None:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(char not in "0123456789abcdef" for char in value)
    ):
        raise PolicyError("invalid digest")


def _ref_data(ref: ToolRef) -> JsonMapping:
    return {"server": ref.server_id, "tool": ref.name, "schema": ref.schema_digest}


def registry_digest(registry: ToolRegistry) -> str:
    """Fingerprint the exact discovery snapshot, not permission or remote truth."""
    entries: list[JsonValue] = []
    for entry in registry.entries:
        descriptor = entry.descriptor
        entries.append(
            {
                "ref": _ref_data(descriptor.ref),
                "alias": entry.alias,
                "description": JsonObject.from_mapping({"text": descriptor.description}).digest(),
                "annotations": descriptor.annotations.digest(),
                "advisory_effect": descriptor.effect.value,
            }
        )
    return JsonObject.from_mapping({"version": POLICY_VERSION, "entries": entries}).digest()


@dataclass(frozen=True, slots=True)
class ActionScope:
    """Current trusted actor/run and version identities, never model arguments."""

    actor_id: str
    agent_id: str
    run_id: str
    snapshot_digest: str
    config_version: str
    policy_version: str
    integration_version: str
    state_version: str

    def __post_init__(self) -> None:
        for value in (
            self.actor_id,
            self.agent_id,
            self.run_id,
            self.config_version,
            self.policy_version,
            self.integration_version,
            self.state_version,
        ):
            _identity(value)
        _digest(self.snapshot_digest)

    def data(self) -> JsonMapping:
        return {
            "actor": self.actor_id,
            "agent": self.agent_id,
            "run": self.run_id,
            "snapshot": self.snapshot_digest,
            "config": self.config_version,
            "policy": self.policy_version,
            "integration": self.integration_version,
            "state": self.state_version,
        }


@dataclass(frozen=True, slots=True)
class PolicyGrant:
    """An operator-reviewed synthetic grant for one exact ref and destination."""

    ref: ToolRef
    destination: str = field(repr=False)
    effect: ActionEffect
    allow_without_approval: bool = False
    managed_fields: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _identity(self.destination)
        if not isinstance(self.ref, ToolRef) or not isinstance(self.effect, ActionEffect):
            raise PolicyError("invalid trusted grant")
        if not isinstance(self.allow_without_approval, bool) or (
            self.allow_without_approval and self.effect != ActionEffect.READ_ONLY
        ):
            raise PolicyError("only trusted reads can bypass interactive approval")

        if (
            not isinstance(self.managed_fields, tuple)
            or len(self.managed_fields) > MAX_MANAGED_FIELDS
        ):
            raise PolicyError("invalid managed fields")
        for name in self.managed_fields:
            _identity(name)
        if len(set(self.managed_fields)) != len(self.managed_fields):
            raise PolicyError("duplicate managed field")
        if self.managed_fields and self.allow_without_approval:
            raise PolicyError("managed credentials require approval")

    def data(self) -> JsonMapping:
        data: JsonMapping = {
            "ref": _ref_data(self.ref),
            "destination": self.destination,
            "effect": self.effect.value,
            "allow_without_approval": self.allow_without_approval,
        }
        if self.managed_fields:
            fields: list[JsonValue] = [name for name in sorted(self.managed_fields)]
            data["managed_fields"] = fields
        return data


@dataclass(frozen=True, slots=True)
class EffectiveAction:
    """Canonical action identity. Construction alone does not authorize it."""

    scope: ActionScope
    policy_digest: str
    action_id: str
    call_id: str
    ref: ToolRef
    destination: str = field(repr=False)
    arguments: JsonObject = field(repr=False)
    effect: ActionEffect
    secret_references: tuple[SecretRef, ...] = field(default=(), repr=False)

    def __post_init__(self) -> None:
        for value in (self.action_id, self.call_id, self.destination):
            _identity(value)
        _digest(self.policy_digest)
        if not isinstance(self.scope, ActionScope) or not isinstance(self.ref, ToolRef):
            raise PolicyError("invalid action scope or reference")
        if not isinstance(self.arguments, JsonObject) or not isinstance(self.effect, ActionEffect):
            raise PolicyError("invalid effective action")

        if (
            not isinstance(self.secret_references, tuple)
            or len(self.secret_references) > MAX_MANAGED_FIELDS
        ):
            raise PolicyError("invalid secret references")
        seen: set[str] = set()
        for reference in self.secret_references:
            if not isinstance(reference, SecretRef):
                raise PolicyError("invalid secret reference")
            scope = reference.scope
            if (
                scope.agent_id != self.scope.agent_id
                or scope.ref != self.ref
                or scope.destination != self.destination
                or scope.field_name in seen
            ):
                raise PolicyError("invalid action secret scope")
            seen.add(scope.field_name)

    def digest(self) -> str:
        references: list[JsonValue] = [
            {
                "version": reference.version,
                "id": reference.reference_id,
                "generation": reference.generation,
                "field": reference.scope.field_name,
            }
            for reference in sorted(self.secret_references, key=lambda item: item.scope.field_name)
        ]
        return JsonObject.from_mapping(
            {
                "version": REFERENCE_ACTION_VERSION if references else POLICY_VERSION,
                "scope": self.scope.data(),
                "policy_digest": self.policy_digest,
                "action": self.action_id,
                "call": self.call_id,
                "ref": _ref_data(self.ref),
                "destination": self.destination,
                "arguments": self.arguments.to_mapping(),
                "effect": self.effect.value,
                "secret_binding": {
                    "version": 2 if references else 1,
                    "references": references,
                },
            }
        ).digest()


@dataclass(frozen=True, slots=True)
class PolicySnapshot:
    """Immutable run-scoped trusted policy. Empty grants mean deny all."""

    scope: ActionScope
    grants: tuple[PolicyGrant, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.scope, ActionScope) or not isinstance(self.grants, tuple):
            raise PolicyError("invalid policy snapshot")
        if len(self.grants) > MAX_TOOLS:
            raise PolicyError("too many policy grants")
        seen: set[tuple[str, str, str]] = set()
        for grant in self.grants:
            if not isinstance(grant, PolicyGrant):
                raise PolicyError("invalid policy grant")
            key = (grant.ref.server_id, grant.ref.name, grant.destination)
            if key in seen:
                raise PolicyError("ambiguous policy grant")
            seen.add(key)

    def digest(self) -> str:
        grants: list[JsonValue] = [
            grant.data()
            for grant in sorted(
                self.grants,
                key=lambda g: (g.ref.server_id, g.ref.name, g.destination),
            )
        ]
        return JsonObject.from_mapping(
            {"version": POLICY_VERSION, "scope": self.scope.data(), "grants": grants}
        ).digest()

    def _grant(self, ref: ToolRef, destination: str) -> PolicyGrant | None:
        for grant in self.grants:
            if grant.ref == ref and grant.destination == destination:
                return grant
        return None

    def prepare(
        self,
        registry: ToolRegistry,
        proposal: ToolProposal,
        destination: str,
        action_id: str,
        *,
        store: SecretStore | None = None,
    ) -> EffectiveAction:
        """Resolve and validate an untrusted proposal against trusted local inputs."""
        if registry_digest(registry) != self.scope.snapshot_digest:
            raise PolicyError("stale registry snapshot")
        try:
            descriptor = registry.resolve(proposal.alias)
            grant = self._grant(descriptor.ref, destination)
            if grant is None:
                raise PolicyError("no exact policy grant")
            (projected,) = registry.project((descriptor.ref,))
        except RegistryError:
            raise PolicyError("unknown or unsupported tool") from None
        references: tuple[SecretRef, ...] = ()
        if grant.managed_fields:
            plan = self._managed_plan(grant, descriptor.effective_schema, store)
            references = plan.references
            if not validate_arguments(proposal.arguments, plan.projected_schema()):
                raise PolicyError("invalid managed proposal arguments")
        elif not validate_arguments(proposal.arguments, projected.schema) or not validate_arguments(
            proposal.arguments, descriptor.effective_schema
        ):
            raise PolicyError("invalid proposal arguments")
        return EffectiveAction(
            self.scope,
            self.digest(),
            action_id,
            proposal.call_id,
            descriptor.ref,
            destination,
            proposal.arguments,
            grant.effect,
            references,
        )

    def _managed_plan(
        self, grant: PolicyGrant, schema: JsonObject, store: SecretStore | None
    ) -> ManagedProjection:
        if store is None:
            raise PolicyError("credential store required")
        try:
            references = tuple(
                store.current(SecretScope(self.scope.agent_id, grant.ref, grant.destination, name))
                for name in grant.managed_fields
            )
            return ManagedProjection(
                self.scope.agent_id,
                grant.ref,
                grant.destination,
                schema,
                grant.managed_fields,
                references,
            )
        except Exception:
            # Backend exceptions must not leak raw credential data.
            raise PolicyError("credential binding unavailable") from None

    def evaluate(
        self,
        action: EffectiveAction,
        registry: ToolRegistry,
        *,
        store: SecretStore | None = None,
    ) -> PolicyVerdict:
        """Evaluate against the current trusted context; never dispatch or approve."""
        if (
            action.scope != self.scope
            or action.policy_digest != self.digest()
            or registry_digest(registry) != self.scope.snapshot_digest
        ):
            return PolicyVerdict(Decision.DENY, Reason.STALE_CONTEXT)
        grant = self._grant(action.ref, action.destination)
        if grant is None:
            return PolicyVerdict(Decision.DENY, Reason.NO_GRANT)
        if action.effect != grant.effect:
            return PolicyVerdict(Decision.DENY, Reason.EFFECT_MISMATCH)
        if grant.effect == ActionEffect.DESTRUCTIVE:
            return PolicyVerdict(Decision.DENY, Reason.DESTRUCTIVE)
        try:
            (projected,) = registry.project((action.ref,))
            descriptor = registry.resolve(projected.alias)
        except RegistryError:
            return PolicyVerdict(Decision.DENY, Reason.STALE_CONTEXT)
        if descriptor.ref != action.ref:
            return PolicyVerdict(Decision.DENY, Reason.STALE_CONTEXT)
        if grant.managed_fields:
            try:
                plan = self._managed_plan(grant, descriptor.effective_schema, store)
            except PolicyError:
                return PolicyVerdict(Decision.DENY, Reason.SECRET_BINDING)
            if set(action.secret_references) != set(plan.references):
                return PolicyVerdict(Decision.DENY, Reason.SECRET_BINDING)
            if not validate_arguments(action.arguments, plan.projected_schema()):
                return PolicyVerdict(Decision.DENY, Reason.INVALID_ARGUMENTS)
        elif action.secret_references:
            return PolicyVerdict(Decision.DENY, Reason.SECRET_BINDING)
        elif not validate_arguments(action.arguments, descriptor.effective_schema):
            return PolicyVerdict(Decision.DENY, Reason.INVALID_ARGUMENTS)
        if grant.effect == ActionEffect.READ_ONLY and grant.allow_without_approval:
            return PolicyVerdict(Decision.ALLOW, Reason.TRUSTED_READ)
        return PolicyVerdict(Decision.APPROVAL_REQUIRED, Reason.APPROVAL_NEEDED)
