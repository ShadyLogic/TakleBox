"""Configuration validation tests; no real endpoints or credentials."""

import tempfile
import unittest
from pathlib import Path

from taklebox.config import MAX_BYTES, ConfigError, load_config, parse_config

BASE = """version: 1
agent:
  id: fixture
  name: Fixture
  personality: A synthetic agent.
inference:
  provider: ollama
  endpoint: http://127.0.0.1:11434
  model: fixture-model
"""
SERVERS = """mcp_servers:
  alpha:
    transport: streamable_http
    url: http://127.0.0.1:8000/mcp
"""
GRANTS = """grants:
  alpha:
    allow: [lookup]
    approval: read_only
"""


class ConfigTests(unittest.TestCase):
    def test_defaults(self) -> None:
        config = parse_config(BASE)
        self.assertEqual(config.version, 1)
        self.assertEqual(config.agent.id, "fixture")
        self.assertEqual(config.mcp_servers, ())
        self.assertEqual(config.grants, ())
        self.assertEqual(config.execution.max_tool_calls, 8)
        self.assertFalse(config.inference.allow_remote)

    def test_multiple_servers_and_grants(self) -> None:
        beta = "  beta:\n    transport: streamable_http\n    url: http://[::1]:8001/mcp\n"
        config = parse_config(BASE + SERVERS + beta + GRANTS)
        self.assertEqual(tuple(s.id for s in config.mcp_servers), ("alpha", "beta"))
        self.assertEqual(config.grants[0].allow, ("lookup",))
        self.assertEqual(config.grants[0].approval, "read_only")

    def test_version_and_unknown_fields(self) -> None:
        for text in (
            BASE.replace("version: 1", "version: 2"),
            BASE.replace("version: 1", "version: true"),
            BASE + "extra: 1\n",
            BASE + "  token: synthetic-secret\n",
            BASE + "memory: {persistent: true}\n",
        ):
            with self.subTest(text=text), self.assertRaises(ConfigError):
                parse_config(text)

    def test_yaml_safety(self) -> None:
        for text in (
            BASE + "version: 1\n",
            BASE.replace("name: Fixture", "name: Fixture\n  name: Other"),
            BASE.replace("name: Fixture", "name: &anchor Fixture"),
            BASE.replace("name: Fixture", "name: *anchor"),
            BASE.replace("name: Fixture", "name: !!python/object:object {}"),
            BASE + "---\nversion: 1\n",
            BASE + "1: value\n",
            "x" * (MAX_BYTES + 1),
            "x: " + "[" * 20 + "0" + "]" * 20,
            "x: [" + "0," * 5000 + "]",
        ):
            with self.assertRaises(ConfigError):
                parse_config(text)

    def test_remote_requires_opt_in_and_tls(self) -> None:
        for endpoint in (
            "http://example.invalid:11434",
            "https://example.invalid:11434",
            "http://user:synthetic@127.0.0.1:11434",
            "http://127.0.0.1:11434?key=x",
            "http://127.0.0.1:0",
            "file:///tmp/fixture",
            "http://127.0.0.1:99999",
        ):
            with self.subTest(endpoint=endpoint), self.assertRaises(ConfigError):
                parse_config(BASE.replace("http://127.0.0.1:11434", endpoint))
        remote = BASE.replace("http://127.0.0.1:11434", "https://example.invalid")
        self.assertTrue(parse_config(remote + "  allow_remote: true\n").inference.allow_remote)
        with self.assertRaises(ConfigError):
            parse_config(remote.replace("https:", "http:") + "  allow_remote: true\n")

    def test_grants_reject_unsafe_values(self) -> None:
        for grants in (
            GRANTS.replace("alpha:", "beta:"),
            GRANTS.replace("lookup", '"*"'),
            GRANTS.replace("lookup", "lookup, lookup"),
            GRANTS.replace("read_only", "never"),
        ):
            with self.subTest(grants=grants), self.assertRaises(ConfigError):
                parse_config(BASE + SERVERS + grants)

    def test_personality_paths(self) -> None:
        for path in ("../private.md", "/tmp/private.md", "C:/private.md", "test.txt"):
            text = BASE.replace("personality: A synthetic agent.", f"personality_file: {path}")
            with self.subTest(path=path), self.assertRaises(ConfigError):
                parse_config(text)
        text = BASE.replace("personality: A synthetic agent.", "personality_file: personas/test.md")
        self.assertEqual(parse_config(text).agent.personality_file, "personas/test.md")

    def test_parameters_and_limits(self) -> None:
        config = parse_config(BASE + "  parameters: {num_ctx: 4096, temperature: 0.7}\n")
        self.assertEqual(dict(config.inference.parameters), {"num_ctx": 4096, "temperature": 0.7})
        for suffix in (
            "  parameters: {num_ctx: true}\n",
            "  parameters: {temperature: .nan}\n",
            "  parameters: {top_p: 1.1}\n",
            "  parameters: {num_predict: 5}\n",
            "execution: {max_tool_calls: -1}\n",
            "execution: {max_tokens: true}\n",
            "execution: {max_duration_seconds: 1, request_timeout_seconds: 2}\n",
        ):
            with self.subTest(suffix=suffix), self.assertRaises(ConfigError):
                parse_config(BASE + suffix)

    def test_file_and_sanitized_errors(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "agent.yaml"
            path.write_text(BASE, encoding="utf-8")
            self.assertEqual(load_config(path), parse_config(BASE))
            path.write_bytes(b"\xff")
            with self.assertRaises(ConfigError):
                load_config(path)
        with self.assertRaises(ConfigError) as failure:
            parse_config(BASE + "  token: synthetic-secret\n")
        self.assertNotIn("synthetic-secret", str(failure.exception))
