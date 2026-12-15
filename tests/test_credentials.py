"""Synthetic reference and managed projection contract tests; no credential values."""

import unittest
from dataclasses import replace

from taklebox.core.contracts import JsonObject, ToolDescriptor, ToolRef
from taklebox.core.credentials import (
    MAX_GENERATION,
    CredentialError,
    ManagedProjection,
    SecretRef,
    SecretScope,
)
from taklebox.core.registry import ToolRegistry
from taklebox.core.validation import project_flat_schema, validate_arguments

SCHEMA = JsonObject(
    '{"type":"object","properties":{"query":{"type":"string"},'
    '"managed":{"type":"string","description":"private field metadata"},'
    '"optional":{"type":"string"},"count":{"type":"integer"}},'
    '"required":["query","managed"],"additionalProperties":false}'
)
REF = ToolRef("alpha", "lookup", SCHEMA.digest())
SCOPE = SecretScope("agent", REF, "destination", "managed")
REFERENCE = SecretRef("fixture-ref", SCOPE, 1)
PLAN = ManagedProjection("agent", REF, "destination", SCHEMA, ("managed",), (REFERENCE,))
ARGUMENTS = JsonObject('{"query":"sample"}')


class CredentialTests(unittest.TestCase):
    def test_reference_contract_bounds_and_version(self) -> None:
        for value in ("", " ", "x" * 129, "x/y", "é"):
            with self.subTest(value=value):
                with self.assertRaises(CredentialError):
                    replace(REFERENCE, reference_id=value)
        for generation in (0, -1, True, MAX_GENERATION + 1):
            with self.subTest(generation=generation):
                with self.assertRaises(CredentialError):
                    replace(REFERENCE, generation=generation)
        for version in (0, 2, True):
            with self.subTest(version=version):
                with self.assertRaises(CredentialError):
                    replace(REFERENCE, version=version)
        self.assertEqual(replace(REFERENCE, generation=MAX_GENERATION).generation, MAX_GENERATION)
        self.assertNotIn("fixture-ref", repr(REFERENCE))
        self.assertNotIn("destination=", repr(SCOPE))
        self.assertNotEqual(REFERENCE, replace(REFERENCE, generation=2))

    def test_scope_identity_is_bounded(self) -> None:
        for value in ("", " ", "x" * 1025):
            with self.subTest(value=value):
                with self.assertRaises(CredentialError):
                    replace(SCOPE, agent_id=value)
                with self.assertRaises(CredentialError):
                    replace(SCOPE, destination=value)
                with self.assertRaises(CredentialError):
                    replace(SCOPE, field_name=value)

    def test_projection_retains_authoritative_ref_and_hides_managed_metadata(self) -> None:
        registry = ToolRegistry.build(
            (ToolDescriptor(REF, SCHEMA, description="untrusted tool metadata"),)
        )
        (ordinary,) = registry.project((REF,))
        projected = PLAN.project(registry)
        self.assertEqual(projected.alias, ordinary.alias)
        self.assertEqual(projected.ref, REF)
        self.assertEqual(ordinary.schema, project_flat_schema(SCHEMA))
        self.assertEqual(registry.resolve(projected.alias).effective_schema, SCHEMA)
        self.assertEqual(
            projected.schema,
            JsonObject(
                '{"type":"object","properties":{"query":{"type":"string"},'
                '"optional":{"type":"string"},"count":{"type":"integer"}},'
                '"required":["query"]}'
            ),
        )
        self.assertEqual(projected.description, "")
        self.assertNotIn("private field metadata", projected.schema.text)
        self.assertNotIn("fixture-ref", projected.schema.text)
        self.assertTrue(validate_arguments(ARGUMENTS, projected.schema))
        self.assertFalse(validate_arguments(ARGUMENTS, SCHEMA))
        with self.assertRaises(CredentialError):
            PLAN.project(ToolRegistry.build(()))

    def test_missing_duplicate_wrong_scope_and_nonstring_fields(self) -> None:
        for fields in ((), ("managed", "managed"), ("count",), ("unknown",)):
            with self.subTest(fields=fields):
                with self.assertRaises(CredentialError):
                    replace(PLAN, managed_fields=fields)
        for references in (
            (),
            (REFERENCE, REFERENCE),
            (replace(REFERENCE, scope=replace(SCOPE, agent_id="other")),),
            (replace(REFERENCE, scope=replace(SCOPE, destination="other")),),
            (replace(REFERENCE, scope=replace(SCOPE, field_name="optional")),),
            (replace(REFERENCE, scope=replace(SCOPE, ref=replace(REF, server_id="beta"))),),
            (replace(REFERENCE, scope=replace(SCOPE, ref=replace(REF, name="other"))),),
        ):
            with self.subTest(references=references):
                with self.assertRaises(CredentialError):
                    replace(PLAN, references=references)
        with self.assertRaises(CredentialError):
            replace(PLAN, effective_schema=JsonObject('{"type":"object","properties":{}}'))

    def test_unsupported_authoritative_schema_is_rejected(self) -> None:
        schema = JsonObject(
            '{"type":"object","properties":{"managed":{"type":"string","minLength":1}}}'
        )
        ref = replace(REF, schema_digest=schema.digest())
        reference = replace(REFERENCE, scope=replace(SCOPE, ref=ref))
        with self.assertRaises(CredentialError):
            ManagedProjection("agent", ref, "destination", schema, ("managed",), (reference,))

    def test_nonsecret_arguments_and_current_reference_set(self) -> None:
        for arguments, expected in (
            (ARGUMENTS, True),
            (JsonObject('{"query":"sample","count":2}'), True),
            (JsonObject('{"query":"sample","managed":"model-supplied"}'), False),
            (JsonObject('{"query":"sample","managed":null}'), False),
            (JsonObject('{"query":"sample","extra":"value"}'), False),
            (JsonObject('{"query":"sample","count":true}'), False),
            (JsonObject(), False),
        ):
            with self.subTest(arguments=arguments):
                self.assertEqual(
                    PLAN.validate_nonsecret(
                        arguments,
                        agent_id="agent",
                        ref=REF,
                        destination="destination",
                        current_references=(REFERENCE,),
                    ),
                    expected,
                )
        for references in (
            (),
            (replace(REFERENCE, generation=2),),
            (replace(REFERENCE, reference_id="replacement"),),
            (replace(REFERENCE, scope=replace(SCOPE, agent_id="other")),),
        ):
            with self.subTest(references=references):
                self.assertFalse(
                    PLAN.validate_nonsecret(
                        ARGUMENTS,
                        agent_id="agent",
                        ref=REF,
                        destination="destination",
                        current_references=references,
                    )
                )
        for agent, ref, destination in (
            ("other", REF, "destination"),
            ("agent", replace(REF, server_id="beta"), "destination"),
            ("agent", replace(REF, schema_digest="0" * 64), "destination"),
            ("agent", REF, "other"),
        ):
            with self.subTest(agent=agent, ref=ref, destination=destination):
                self.assertFalse(
                    PLAN.validate_nonsecret(
                        ARGUMENTS,
                        agent_id=agent,
                        ref=ref,
                        destination=destination,
                        current_references=(REFERENCE,),
                    )
                )

    def test_optional_managed_field_and_order_independent_current_bindings(self) -> None:
        optional = SecretRef("optional-ref", replace(SCOPE, field_name="optional"), 1)
        plan = replace(
            PLAN,
            managed_fields=("managed", "optional"),
            references=(REFERENCE, optional),
        )
        self.assertTrue(
            plan.validate_nonsecret(
                ARGUMENTS,
                agent_id="agent",
                ref=REF,
                destination="destination",
                current_references=(optional, REFERENCE),
            )
        )
        self.assertFalse(
            plan.validate_nonsecret(
                JsonObject('{"query":"sample","optional":"model-supplied"}'),
                agent_id="agent",
                ref=REF,
                destination="destination",
                current_references=(REFERENCE, optional),
            )
        )
        with self.assertRaises(CredentialError):
            replace(plan, references=(REFERENCE,))
