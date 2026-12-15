"""Synthetic scoped store tests; values generated only in memory."""

import unittest
from dataclasses import replace
from uuid import uuid4

from taklebox.core.contracts import ToolRef
from taklebox.core.credentials import CredentialError, SecretScope
from taklebox.core.secret_store import MAX_SECRET_BYTES, SecretStore, SecretValue
from taklebox.secret_store import MAX_ACTIVE_SECRETS, InMemorySecretStore

SCOPE = SecretScope("agent", ToolRef("alpha", "lookup", "a" * 64), "target", "managed")


def _canary() -> SecretValue:
    return SecretValue(f"synthetic-{uuid4().hex}")


class SecretStoreTests(unittest.TestCase):
    def test_exact_scope_and_generation_lifecycle(self) -> None:
        store: SecretStore = InMemorySecretStore()
        original = _canary()
        reference = store.put(SCOPE, original)
        self.assertEqual(reference, store.current(SCOPE))
        self.assertIs(store.resolve(SCOPE, reference), original)
        self.assertNotIn(original.value, reference.reference_id)
        with self.assertRaises(CredentialError):
            store.put(SCOPE, _canary())
        self.assertEqual(store.current(SCOPE), reference)
        replacement = _canary()
        rotated = store.rotate(SCOPE, reference, replacement)
        self.assertEqual(rotated.reference_id, reference.reference_id)
        self.assertEqual(rotated.generation, reference.generation + 1)
        self.assertEqual(store.current(SCOPE), rotated)
        self.assertIs(store.resolve(SCOPE, rotated), replacement)
        with self.assertRaises(CredentialError):
            store.resolve(SCOPE, reference)
        with self.assertRaises(CredentialError):
            store.rotate(SCOPE, reference, _canary())
        with self.assertRaises(CredentialError):
            store.revoke(SCOPE, reference)
        store.revoke(SCOPE, rotated)
        with self.assertRaises(CredentialError):
            store.current(SCOPE)
        with self.assertRaises(CredentialError):
            store.resolve(SCOPE, rotated)
        recreated = store.put(SCOPE, _canary())
        self.assertNotEqual(recreated.reference_id, rotated.reference_id)
        with self.assertRaises(CredentialError):
            store.resolve(SCOPE, rotated)

    def test_scope_mismatch_and_forged_references_do_not_modify_entries(self) -> None:
        store = InMemorySecretStore()
        value = _canary()
        reference = store.put(SCOPE, value)
        for scope in (
            replace(SCOPE, agent_id="other"),
            replace(SCOPE, ref=replace(SCOPE.ref, server_id="beta")),
            replace(SCOPE, ref=replace(SCOPE.ref, name="other")),
            replace(SCOPE, ref=replace(SCOPE.ref, schema_digest="b" * 64)),
            replace(SCOPE, destination="other"),
            replace(SCOPE, field_name="other"),
        ):
            with self.subTest(scope=scope):
                separate = store.put(scope, _canary())
                with self.assertRaises(CredentialError):
                    store.resolve(scope, reference)
                with self.assertRaises(CredentialError):
                    store.resolve(SCOPE, separate)
                with self.assertRaises(CredentialError):
                    store.resolve(SCOPE, replace(reference, scope=scope))
                with self.assertRaises(CredentialError):
                    store.rotate(scope, reference, _canary())
                with self.assertRaises(CredentialError):
                    store.revoke(scope, reference)
                self.assertEqual(store.current(scope), separate)
                self.assertIs(store.resolve(SCOPE, reference), value)
        for forged in (
            replace(reference, generation=reference.generation + 1),
            replace(reference, reference_id="unissued"),
        ):
            with self.subTest(forged=forged):
                with self.assertRaises(CredentialError):
                    store.resolve(SCOPE, forged)
        self.assertEqual(store.current(SCOPE), reference)

    def test_restart_requires_new_reference(self) -> None:
        original = InMemorySecretStore()
        reference = original.put(SCOPE, _canary())
        reopened = InMemorySecretStore()
        with self.assertRaises(CredentialError):
            reopened.current(SCOPE)
        with self.assertRaises(CredentialError):
            reopened.resolve(SCOPE, reference)
        new_reference = reopened.put(SCOPE, _canary())
        self.assertNotEqual(new_reference, reference)
        with self.assertRaises(CredentialError):
            reopened.resolve(SCOPE, reference)

    def test_capacity_released_only_by_current_revocation(self) -> None:
        store = InMemorySecretStore()
        references = [
            store.put(replace(SCOPE, field_name=f"field-{index}"), _canary())
            for index in range(MAX_ACTIVE_SECRETS)
        ]
        with self.assertRaises(CredentialError):
            store.put(SCOPE, _canary())
        first = references[0]
        updated = store.rotate(first.scope, first, _canary())
        with self.assertRaises(CredentialError):
            store.revoke(first.scope, first)
        with self.assertRaises(CredentialError):
            store.put(SCOPE, _canary())
        store.revoke(updated.scope, updated)
        self.assertEqual(store.put(SCOPE, _canary()).scope, SCOPE)

    def test_value_bounds_and_safe_diagnostics(self) -> None:
        exact = SecretValue("é" * (MAX_SECRET_BYTES // 2))
        self.assertEqual(len(exact.value.encode("utf-8")), MAX_SECRET_BYTES)
        for invalid in ("", "\ud800", "é" * (MAX_SECRET_BYTES // 2 + 1)):
            with self.subTest(length=len(invalid)):
                with self.assertRaises(CredentialError):
                    SecretValue(invalid)
        value = _canary()
        store = InMemorySecretStore()
        reference = store.put(SCOPE, value)
        self.assertNotIn(value.value, repr(value))
        self.assertNotIn(value.value, str(value))
        self.assertNotIn(value.value, repr(store))
        self.assertNotIn(value.value, repr(reference))
        with self.assertRaises(CredentialError) as error:
            store.put(SCOPE, value)
        self.assertNotIn(value.value, str(error.exception))
        with self.assertRaises(CredentialError) as error:
            store.resolve(SCOPE, replace(reference, generation=2))
        self.assertNotIn(value.value, str(error.exception))
