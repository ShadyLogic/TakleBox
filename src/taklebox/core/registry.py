"""Immutable discovery snapshots and explicit model-facing schema projections."""

import hashlib
import json
import re
from dataclasses import dataclass

from taklebox.core.contracts import JsonObject, ProjectedTool, ToolDescriptor, ToolRef
from taklebox.core.validation import SchemaError, project_flat_schema

MAX_TOOLS = 256


class RegistryError(ValueError):
    """Sanitized registry or projection error."""


def _alias(ref: ToolRef) -> str:
    prefix = re.sub(r"[^A-Za-z0-9_-]", "_", f"{ref.server_id}_{ref.name}")[:36]
    identity = json.dumps(
        [ref.server_id, ref.name, ref.schema_digest], ensure_ascii=True, separators=(",", ":")
    )
    suffix = hashlib.sha256(identity.encode("ascii")).hexdigest()[:24]
    return f"t_{prefix}_{suffix}"


def _project_schema(schema: JsonObject) -> JsonObject:
    """Restrict initial projections; never replace the authoritative schema."""
    try:
        return project_flat_schema(schema)
    except SchemaError as exc:
        raise RegistryError(str(exc)) from None


@dataclass(frozen=True, slots=True)
class RegistryEntry:
    descriptor: ToolDescriptor
    alias: str


@dataclass(frozen=True, slots=True)
class ToolRegistry:
    """One discovery snapshot. Neither discovery nor projection authorizes dispatch."""

    entries: tuple[RegistryEntry, ...]

    @classmethod
    def build(cls, descriptors: tuple[ToolDescriptor, ...]) -> "ToolRegistry":
        if len(descriptors) > MAX_TOOLS:
            raise RegistryError("discovery exceeds tool limit")
        identities: set[tuple[str, str]] = set()
        aliases: set[str] = set()
        entries: list[RegistryEntry] = []
        for descriptor in sorted(descriptors, key=lambda d: (d.ref.server_id, d.ref.name)):
            ref = descriptor.ref
            identity = (ref.server_id, ref.name)
            alias = _alias(ref)
            if identity in identities or alias in aliases:
                raise RegistryError("ambiguous tool identity or alias")
            identities.add(identity)
            aliases.add(alias)
            entries.append(RegistryEntry(descriptor, alias))
        return cls(tuple(entries))

    def resolve(self, alias: str) -> ToolDescriptor:
        for entry in self.entries:
            if entry.alias == alias:
                return entry.descriptor
        raise RegistryError("unknown or stale tool alias")

    def project(self, selected: tuple[ToolRef, ...] = ()) -> tuple[ProjectedTool, ...]:
        """Expose only exact caller-selected refs; empty selection exposes nothing."""
        refs = set(selected)
        known = {entry.descriptor.ref for entry in self.entries}
        if len(refs) != len(selected) or not refs <= known:
            raise RegistryError("duplicate, unknown or stale selected tool")
        return tuple(
            ProjectedTool(
                entry.alias,
                entry.descriptor.ref,
                _project_schema(entry.descriptor.effective_schema),
                entry.descriptor.description,
            )
            for entry in self.entries
            if entry.descriptor.ref in refs
        )
