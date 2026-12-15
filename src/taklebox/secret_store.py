"""Bounded synthetic in-memory adapter; not a production vault."""

from dataclasses import dataclass, field
from uuid import uuid4

from taklebox.core.credentials import MAX_GENERATION, CredentialError, SecretRef, SecretScope
from taklebox.core.secret_store import SecretValue

MAX_ACTIVE_SECRETS = 256


@dataclass(frozen=True, slots=True)
class _Entry:
    reference: SecretRef
    value: SecretValue = field(repr=False)


class InMemorySecretStore:
    """One trusted serial caller; no disk, network, concurrency or restart guarantee."""

    def __init__(self) -> None:
        self._entries: dict[SecretScope, _Entry] = {}
        self._namespace = uuid4().hex
        self._issued = 0

    def _validate_scope(self, scope: SecretScope) -> None:
        if not isinstance(scope, SecretScope):
            raise CredentialError("invalid secret scope")

    def _validate_value(self, value: SecretValue) -> None:
        if not isinstance(value, SecretValue):
            raise CredentialError("invalid secret value")

    def _current_entry(self, scope: SecretScope) -> _Entry:
        self._validate_scope(scope)
        entry = self._entries.get(scope)
        if entry is None:
            raise CredentialError("secret unavailable")
        return entry

    def _exact_entry(self, scope: SecretScope, reference: SecretRef) -> _Entry:
        entry = self._current_entry(scope)
        if not isinstance(reference, SecretRef) or entry.reference != reference:
            raise CredentialError("secret reference not current")
        return entry

    def put(self, scope: SecretScope, value: SecretValue) -> SecretRef:
        self._validate_scope(scope)
        self._validate_value(value)
        if scope in self._entries:
            raise CredentialError("secret scope already occupied")
        if len(self._entries) >= MAX_ACTIVE_SECRETS or self._issued >= MAX_GENERATION:
            raise CredentialError("secret store capacity exhausted")
        self._issued += 1
        reference = SecretRef(f"{self._namespace}-{self._issued}", scope, 1)
        self._entries[scope] = _Entry(reference, value)
        return reference

    def current(self, scope: SecretScope) -> SecretRef:
        return self._current_entry(scope).reference

    def resolve(self, scope: SecretScope, reference: SecretRef) -> SecretValue:
        return self._exact_entry(scope, reference).value

    def rotate(
        self, scope: SecretScope, reference: SecretRef, value: SecretValue
    ) -> SecretRef:
        self._exact_entry(scope, reference)
        self._validate_value(value)
        if reference.generation >= MAX_GENERATION:
            raise CredentialError("secret generation exhausted")
        updated = SecretRef(reference.reference_id, scope, reference.generation + 1)
        self._entries[scope] = _Entry(updated, value)
        return updated

    def revoke(self, scope: SecretScope, reference: SecretRef) -> None:
        self._exact_entry(scope, reference)
        del self._entries[scope]
