"""Synthetic registry tests; no SDK, network or tool execution."""

import re
import unittest
from unittest.mock import patch

from taklebox.core.contracts import Effect, JsonObject, ToolDescriptor, ToolRef
from taklebox.core.registry import MAX_TOOLS, RegistryError, ToolRegistry

SCHEMA = JsonObject(
    '{"type":"object","properties":{"query":{"type":"string"}},'
    '"required":["query"],"additionalProperties":false}'
)


def descriptor(server: str, name: str, schema: JsonObject = SCHEMA) -> ToolDescriptor:
    return ToolDescriptor(ToolRef(server, name, schema.digest()), schema)


class RegistryTests(unittest.TestCase):
    def test_independent_namespaces_and_determinism(self) -> None:
        alpha = descriptor("alpha", "lookup")
        beta = descriptor("beta", "lookup")
        registry = ToolRegistry.build((beta, alpha))
        self.assertEqual(registry, ToolRegistry.build((alpha, beta)))
        self.assertNotEqual(registry.entries[0].alias, registry.entries[1].alias)
        self.assertEqual(registry.resolve(registry.entries[0].alias), alpha)
        self.assertEqual(registry.resolve(registry.entries[1].alias), beta)

    def test_provider_alias_shape_and_ambiguity(self) -> None:
        left = descriptor("alpha", "one.two")
        right = descriptor("alpha", "one_two")
        long = descriptor("beta", "é" * 200)
        registry = ToolRegistry.build((left, right, long))
        aliases = [entry.alias for entry in registry.entries]
        self.assertEqual(len(set(aliases)), 3)
        for alias in aliases:
            self.assertIsNotNone(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", alias))
        with patch("taklebox.core.registry._alias", return_value="same"):
            with self.assertRaises(RegistryError):
                ToolRegistry.build((left, right))

    def test_duplicate_identity_and_limit(self) -> None:
        first = descriptor("alpha", "lookup")
        second = descriptor("alpha", "lookup", JsonObject('{"type":"object"}'))
        with self.assertRaises(RegistryError):
            ToolRegistry.build((first, second))
        with self.assertRaises(RegistryError):
            ToolRegistry.build(tuple(descriptor("alpha", str(i)) for i in range(MAX_TOOLS + 1)))

    def test_default_empty_and_exact_projection(self) -> None:
        alpha = descriptor("alpha", "lookup")
        beta = descriptor("beta", "lookup")
        registry = ToolRegistry.build((alpha, beta))
        self.assertEqual(registry.project(), ())
        (projected,) = registry.project((alpha.ref,))
        self.assertEqual(projected.ref, alpha.ref)
        self.assertEqual(registry.resolve(projected.alias), alpha)
        self.assertEqual(alpha.effect, Effect.UNKNOWN)
        self.assertNotIn("additionalProperties", projected.schema.to_mapping())
        self.assertIs(alpha.effective_schema.to_mapping()["additionalProperties"], False)
        self.assertEqual(alpha.ref.schema_digest, alpha.effective_schema.digest())
        with self.assertRaises(RegistryError):
            registry.project((alpha.ref, alpha.ref))

    def test_schema_change_invalidates_alias_and_ref(self) -> None:
        old = descriptor("alpha", "lookup")
        new = descriptor("alpha", "lookup", JsonObject('{"type":"object","properties":{}}'))
        old_registry = ToolRegistry.build((old,))
        new_registry = ToolRegistry.build((new,))
        with self.assertRaises(RegistryError):
            new_registry.resolve(old_registry.entries[0].alias)
        with self.assertRaises(RegistryError):
            new_registry.project((old.ref,))

    def test_unsupported_schema_is_not_silently_projected(self) -> None:
        schemas = (
            '{"type":"array"}',
            '{"type":"object","properties":{},"additionalProperties":true}',
            '{"type":"object","properties":{},"required":["missing"]}',
            '{"type":"object","properties":{"q":{"type":"string","pattern":"x"}}}',
            '{"type":"object","properties":{"q":{"type":"object"}}}',
            '{"type":"object","properties":{},"oneOf":[]}',
        )
        for source in schemas:
            with self.subTest(source=source):
                tool = descriptor("alpha", "lookup", JsonObject(source))
                registry = ToolRegistry.build((tool,))
                with self.assertRaises(RegistryError):
                    registry.project((tool.ref,))
                self.assertEqual(registry.project(), ())
