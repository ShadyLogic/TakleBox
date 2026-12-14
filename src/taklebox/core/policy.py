"""Immutable synthetic action identity and deny-by-default policy; no dispatch."""

from dataclasses import dataclass, field
from enum import StrEnum

from taklebox.core.contracts import JsonMapping, JsonObject, JsonValue, ToolProposal, ToolRef
from taklebox.core.registry import MAX_TOOLS, RegistryError, ToolRegistry
from taklebox.core.validation import validate_arguments

POLICY_VERSION = 1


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

    def __post_init__(self) -> None:
        _identity(self.destination)
        if not isinstance(self.ref, ToolRef) or not isinstance(self.effect, ActionEffect):
            raise PolicyError("invalid trusted grant")
        if not isinstance(self.allow_without_approval, bool) or (
            self.allow_without_approval and self.effect != ActionEffect.READ_ONLY
        ):
            raise PolicyError("only trusted reads can bypass interactive approval")

    def data(self) -> JsonMapping:
        return {
            "ref": _ref_data(self.ref),
            "destination": self.destination,
            "effect": self.effect.value,
            "allow_without_approval": self.allow_without_approval,
        }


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

    def __post_init__(self) -> None:
        for value in (self.action_id, self.call_id, self.destination):
            _identity(value)
        _digest(self.policy_digest)
        if not isinstance(self.scope, ActionScope) or not isinstance(self.ref, ToolRef):
            raise PolicyError("invalid action scope or reference")
        if not isinstance(self.arguments, JsonObject) or not isinstance(self.effect, ActionEffect):
            raise PolicyError("invalid effective action")

    def digest(self) -> str:
        return JsonObject.from_mapping(
            {
                "version": POLICY_VERSION,
                "scope": self.scope.data(),
                "policy_digest": self.policy_digest,
                "action": self.action_id,
                "call": self.call_id,
                "ref": _ref_data(self.ref),
                "destination": self.destination,
                "arguments": self.arguments.to_mapping(),
                "effect": self.effect.value,
                "secret_binding": {"version": 1, "references": []},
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
        if not validate_arguments(proposal.arguments, projected.schema) or not validate_arguments(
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
        )

    def evaluate(self, action: EffectiveAction, registry: ToolRegistry) -> PolicyVerdict:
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
        if not validate_arguments(action.arguments, descriptor.effective_schema):
            return PolicyVerdict(Decision.DENY, Reason.INVALID_ARGUMENTS)
        if grant.effect == ActionEffect.READ_ONLY and grant.allow_without_approval:
            return PolicyVerdict(Decision.ALLOW, Reason.TRUSTED_READ)
        return PolicyVerdict(Decision.APPROVAL_REQUIRED, Reason.APPROVAL_NEEDED)
