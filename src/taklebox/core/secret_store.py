"""Trusted credential storage boundary; no persistence or authorization policy."""

from dataclasses import dataclass, field
from typing import Protocol

from taklebox.core.credentials import CredentialError, SecretRef, SecretScope

MAX_SECRET_BYTES = 16384


@dataclass(frozen=True, slots=True)
class SecretValue:
    """Short-lived trusted value; never serialize or place in model context."""

    value: str = field(repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.value, str) or not self.value:
            raise CredentialError("invalid secret value")
        try:
            size = len(self.value.encode("utf-8"))
        except UnicodeEncodeError:
            raise CredentialError("invalid secret encoding") from None
        if size > MAX_SECRET_BYTES:
            raise CredentialError("secret exceeds byte limit")


class SecretStore(Protocol):
    """Serial trusted local store; all operations require explicit exact use scope."""

    def put(self, scope: SecretScope, value: SecretValue) -> SecretRef: ...

    def current(self, scope: SecretScope) -> SecretRef: ...

    def resolve(self, scope: SecretScope, reference: SecretRef) -> SecretValue: ...

    def rotate(
        self, scope: SecretScope, reference: SecretRef, value: SecretValue
    ) -> SecretRef: ...

    def revoke(self, scope: SecretScope, reference: SecretRef) -> None: ...
