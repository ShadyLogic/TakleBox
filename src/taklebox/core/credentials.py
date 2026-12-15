"""Scoped reference and managed projection contracts; no values, storage or dispatch."""

from dataclasses import dataclass, field

from taklebox.core.contracts import JsonObject, ProjectedTool, ToolRef
from taklebox.core.registry import RegistryError, ToolRegistry
from taklebox.core.validation import SchemaError, project_flat_schema, validate_arguments

SECRET_REFERENCE_VERSION = 1
MAX_MANAGED_FIELDS = 64
MAX_GENERATION = 2**63 - 1


class CredentialError(ValueError):
    """Sanitized local credential contract failure."""


def _identity(value: str) -> None:
    if not isinstance(value, str) or not value.strip() or len(value) > 1024:
        raise CredentialError("invalid credential scope identity")


@dataclass(frozen=True, slots=True)
class SecretScope:
    """Exact trusted use scope; one agent, destination, tool and managed field."""

    agent_id: str
    ref: ToolRef
    destination: str = field(repr=False)
    field_name: str

    def __post_init__(self) -> None:
        if not isinstance(self.ref, ToolRef):
            raise CredentialError("invalid credential tool reference")
        for value in (
            self.agent_id,
            self.ref.server_id,
            self.ref.name,
            self.destination,
            self.field_name,
        ):
            _identity(value)


@dataclass(frozen=True, slots=True)
class SecretRef:
    """Opaque local reference and generation, never a credential value."""

    reference_id: str = field(repr=False)
    scope: SecretScope
    generation: int
    version: int = SECRET_REFERENCE_VERSION

    def __post_init__(self) -> None:
        if (
            not isinstance(self.reference_id, str)
            or not 1 <= len(self.reference_id) <= 128
            or not self.reference_id.isascii()
            or any(not (char.isalnum() or char in "-_") for char in self.reference_id)
        ):
            raise CredentialError("invalid opaque reference ID")
        if not isinstance(self.scope, SecretScope):
            raise CredentialError("invalid reference scope")
        if type(self.version) is not int or self.version != SECRET_REFERENCE_VERSION:
            raise CredentialError("unsupported secret reference version")
        if type(self.generation) is not int or not 1 <= self.generation <= MAX_GENERATION:
            raise CredentialError("invalid secret generation")


def _managed_schema(schema: JsonObject, names: tuple[str, ...]) -> JsonObject:
    """Remove exactly declared managed strings using the existing closed schema subset."""
    if not isinstance(names, tuple) or not 1 <= len(names) <= MAX_MANAGED_FIELDS:
        raise CredentialError("invalid managed field declaration")
    for name in names:
        _identity(name)
    if len(set(names)) != len(names):
        raise CredentialError("duplicate managed field")
    try:
        data = project_flat_schema(schema).to_mapping()
    except SchemaError:
        raise CredentialError("unsupported managed schema") from None
    properties = data.get("properties")
    required = data.get("required")
    if not isinstance(properties, dict) or not isinstance(required, list):
        raise CredentialError("invalid projected schema")
    for name in names:
        prop = properties.get(name)
        if not isinstance(prop, dict) or prop.get("type") != "string":
            raise CredentialError("managed field must be a declared string")
        del properties[name]
    data["required"] = [name for name in required if name not in names]
    return JsonObject.from_mapping(data)


@dataclass(frozen=True, slots=True)
class ManagedProjection:
    """Trusted local plan; reference validation is not authorization or resolution."""

    agent_id: str
    ref: ToolRef
    destination: str = field(repr=False)
    effective_schema: JsonObject = field(repr=False)
    managed_fields: tuple[str, ...]
    references: tuple[SecretRef, ...] = field(repr=False)

    def __post_init__(self) -> None:
        _identity(self.agent_id)
        _identity(self.destination)
        if (
            not isinstance(self.ref, ToolRef)
            or not isinstance(self.effective_schema, JsonObject)
            or self.ref.schema_digest != self.effective_schema.digest()
        ):
            raise CredentialError("managed projection schema mismatch")
        _managed_schema(self.effective_schema, self.managed_fields)
        if not self._matches_scope(self.references):
            raise CredentialError("missing, duplicate or mismatched managed reference")

    def _matches_scope(self, references: tuple[SecretRef, ...]) -> bool:
        if not isinstance(references, tuple) or len(references) != len(self.managed_fields):
            return False
        seen: set[str] = set()
        for reference in references:
            if not isinstance(reference, SecretRef):
                return False
            scope = reference.scope
            if (
                scope.agent_id != self.agent_id
                or scope.ref != self.ref
                or scope.destination != self.destination
                or scope.field_name not in self.managed_fields
                or scope.field_name in seen
            ):
                return False
            seen.add(scope.field_name)
        return seen == set(self.managed_fields)

    def projected_schema(self) -> JsonObject:
        return _managed_schema(self.effective_schema, self.managed_fields)

    def project(self, registry: ToolRegistry) -> ProjectedTool:
        """Retain the exact registry alias/ref; omit remote tool description."""
        try:
            (projected,) = registry.project((self.ref,))
        except RegistryError:
            raise CredentialError("unknown or unsupported managed tool") from None
        return ProjectedTool(projected.alias, self.ref, self.projected_schema())

    def validate_nonsecret(
        self,
        arguments: JsonObject,
        *,
        agent_id: str,
        ref: ToolRef,
        destination: str,
        current_references: tuple[SecretRef, ...],
    ) -> bool:
        """Compare the current trusted reference set and closed nonsecret schema."""
        return (
            agent_id == self.agent_id
            and ref == self.ref
            and destination == self.destination
            and self._matches_scope(current_references)
            and set(current_references) == set(self.references)
            and isinstance(arguments, JsonObject)
            and validate_arguments(arguments, self.projected_schema())
        )
