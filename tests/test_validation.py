"""Shared validation contracts, independent of provider and transport."""

import unittest

from taklebox.core.contracts import JsonObject
from taklebox.core.validation import (
    MAX_ARGUMENT_BYTES,
    MAX_SCHEMA_BYTES,
    SchemaError,
    project_flat_schema,
    validate_arguments,
)

SCHEMA = JsonObject(
    '{"type":"object","properties":{"s":{"type":"string"},"i":{"type":"integer"},'
    '"n":{"type":"number"},"b":{"type":"boolean"}},"required":["s"],'
    '"additionalProperties":false}'
)


class ValidationTests(unittest.TestCase):
    def test_closed_primitive_subset_and_optional_fields(self) -> None:
        projected = project_flat_schema(SCHEMA)
        for schema in (SCHEMA, projected):
            for source in ('{"s":""}', '{"s":"é","i":-1,"n":1.5,"b":true}', '{"s":"x","n":1}'):
                with self.subTest(schema=schema, source=source):
                    self.assertTrue(validate_arguments(JsonObject(source), schema))
            for source in (
                "{}",
                '{"s":null}',
                '{"s":1}',
                '{"s":"x","i":true}',
                '{"s":"x","i":1.0}',
                '{"s":"x","n":false}',
                '{"s":"x","b":0}',
                '{"s":"x","i":[]}',
                '{"s":"x","n":{}}',
                '{"s":"x","extra":1}',
            ):
                with self.subTest(schema=schema, source=source):
                    self.assertFalse(validate_arguments(JsonObject(source), schema))

    def test_unsupported_or_malformed_schema_rejected_even_with_empty_arguments(self) -> None:
        for source in (
            '{"type":"array"}',
            '{"type":"object"}',
            '{"type":"object","properties":[]}',
            '{"type":"object","properties":{},"required":"q"}',
            '{"type":"object","properties":{},"required":["q"]}',
            '{"type":"object","properties":{},"required":[1]}',
            '{"type":"object","properties":{"q":{"type":"string"}},"required":["q","q"]}',
            '{"type":"object","properties":{},"additionalProperties":true}',
            '{"type":"object","properties":{},"additionalProperties":0}',
            '{"type":"object","properties":{},"additionalProperties":{}}',
            '{"type":"object","properties":{},"title":1}',
            '{"type":"object","properties":{},"description":[]}',
            '{"type":"object","properties":{},"$ref":"https://example.invalid/schema"}',
            '{"type":"object","properties":{},"oneOf":[]}',
            '{"type":"object","properties":{"":{"type":"string"}}}',
            '{"type":"object","properties":{"q":true}}',
            '{"type":"object","properties":{"q":{"type":["string","null"]}}}',
            '{"type":"object","properties":{"q":{"type":"string","minLength":1}}}',
            '{"type":"object","properties":{"q":{"type":"integer","minimum":0}}}',
            '{"type":"object","properties":{"q":{"type":"string","description":false}}}',
            '{"type":"object","properties":{"q":{"type":"array"}}}',
        ):
            with self.subTest(source=source):
                schema = JsonObject(source)
                with self.assertRaises(SchemaError):
                    project_flat_schema(schema)
                self.assertFalse(validate_arguments(JsonObject(), schema))

    def test_effective_validation_does_not_reuse_projected_acceptance(self) -> None:
        projected = JsonObject('{"type":"object","properties":{"q":{"type":"string"}}}')
        effective = JsonObject(
            '{"type":"object","properties":{"q":{"type":"integer"}},"required":["q"]}'
        )
        arguments = JsonObject('{"q":"sample"}')
        self.assertTrue(validate_arguments(arguments, projected))
        self.assertFalse(validate_arguments(arguments, effective))
        self.assertTrue(validate_arguments(JsonObject(), projected))
        self.assertFalse(validate_arguments(JsonObject(), effective))

    def test_empty_closed_schema_and_preserved_description(self) -> None:
        schema = JsonObject('{"type":"object","properties":{}}')
        self.assertTrue(validate_arguments(JsonObject(), schema))
        self.assertFalse(validate_arguments(JsonObject('{"q":1}'), schema))
        effective = JsonObject(
            '{"type":"object","title":"root","properties":'
            '{"q":{"type":"string","description":"query","title":"Q"}}}'
        )
        self.assertEqual(
            project_flat_schema(effective),
            JsonObject(
                '{"type":"object","properties":{"q":{"type":"string","description":"query"}},'
                '"required":[]}'
            ),
        )

    def test_canonical_argument_byte_boundary(self) -> None:
        overhead = len(JsonObject('{"s":""}').text)
        exact = JsonObject.from_mapping({"s": "x" * (MAX_ARGUMENT_BYTES - overhead)})
        too_large = JsonObject.from_mapping({"s": "x" * (MAX_ARGUMENT_BYTES - overhead + 1)})
        self.assertEqual(len(exact.text), MAX_ARGUMENT_BYTES)
        self.assertTrue(validate_arguments(exact, SCHEMA))
        self.assertFalse(validate_arguments(too_large, SCHEMA))
        escaped = JsonObject.from_mapping({"s": "é" * (MAX_ARGUMENT_BYTES // 6 + 1)})
        self.assertGreater(len(escaped.text), MAX_ARGUMENT_BYTES)
        self.assertFalse(validate_arguments(escaped, SCHEMA))

    def test_canonical_schema_byte_boundary(self) -> None:
        empty = JsonObject('{"type":"object","properties":{},"description":""}')
        overhead = len(empty.text)
        exact = JsonObject.from_mapping(
            {"type": "object", "properties": {}, "description": "x" * (MAX_SCHEMA_BYTES - overhead)}
        )
        too_large = JsonObject.from_mapping(
            {
                "type": "object",
                "properties": {},
                "description": "x" * (MAX_SCHEMA_BYTES - overhead + 1),
            }
        )
        self.assertEqual(len(exact.text), MAX_SCHEMA_BYTES)
        self.assertTrue(validate_arguments(JsonObject(), exact))
        project_flat_schema(exact)
        self.assertFalse(validate_arguments(JsonObject(), too_large))
        with self.assertRaises(SchemaError):
            project_flat_schema(too_large)

    def test_projection_expansion_is_bounded(self) -> None:
        base = JsonObject('{"type":"object","properties":{"q":{"type":"string","description":""}}}')
        schema = JsonObject.from_mapping(
            {
                "type": "object",
                "properties": {
                    "q": {
                        "type": "string",
                        "description": "x" * (MAX_SCHEMA_BYTES - len(base.text)),
                    }
                },
            }
        )
        self.assertEqual(len(schema.text), MAX_SCHEMA_BYTES)
        self.assertTrue(validate_arguments(JsonObject(), schema))
        with self.assertRaises(SchemaError):
            project_flat_schema(schema)
