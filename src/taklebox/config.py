"""Strict, data-only configuration parsing. Loading performs no network I/O."""

import math
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import cast
from urllib.parse import urlsplit

import yaml
from yaml.events import AliasEvent, CollectionEndEvent, CollectionStartEvent, NodeEvent
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

MAX_BYTES = 65536
MAX_DEPTH = 16
MAX_EVENTS = 4096


class ConfigError(ValueError):
    """A sanitized configuration diagnostic."""


@dataclass(frozen=True, slots=True)
class AgentConfig:
    id: str
    name: str = field(repr=False)
    personality: str = field(repr=False)
    personality_file: str | None = None


@dataclass(frozen=True, slots=True)
class InferenceConfig:
    provider: str
    endpoint: str = field(repr=False)
    model: str = field(repr=False)
    parameters: tuple[tuple[str, int | float], ...] = ()
    allow_remote: bool = False


@dataclass(frozen=True, slots=True)
class ServerConfig:
    id: str
    url: str = field(repr=False)
    transport: str = "streamable_http"
    allow_remote: bool = False


@dataclass(frozen=True, slots=True)
class Grant:
    server_id: str
    allow: tuple[str, ...]
    approval: str = "required"


@dataclass(frozen=True, slots=True)
class ExecutionConfig:
    max_tool_calls: int = 8
    max_duration_seconds: int = 60
    max_consecutive_errors: int = 3
    max_result_bytes: int = 65536
    request_timeout_seconds: int = 15
    max_tokens: int = 1024


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    version: int
    agent: AgentConfig
    inference: InferenceConfig
    mcp_servers: tuple[ServerConfig, ...]
    grants: tuple[Grant, ...]
    execution: ExecutionConfig


def _check_keys(node: Node) -> None:
    if isinstance(node, MappingNode):
        seen: set[str] = set()
        for key, value in node.value:
            if not isinstance(key, ScalarNode) or key.tag != "tag:yaml.org,2002:str":
                raise ConfigError("YAML mapping keys must be strings")
            if key.value in seen:
                raise ConfigError("duplicate YAML mapping key")
            seen.add(key.value)
            _check_keys(value)
    elif isinstance(node, SequenceNode):
        for child in node.value:
            _check_keys(child)


def _decode(text: str) -> object:
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise ConfigError("configuration exceeds byte limit")
    try:
        depth = 0
        for index, event in enumerate(yaml.parse(text, Loader=yaml.SafeLoader)):
            if index >= MAX_EVENTS:
                raise ConfigError("configuration exceeds YAML event limit")
            if isinstance(event, AliasEvent) or (
                isinstance(event, NodeEvent) and event.anchor is not None
            ):
                raise ConfigError("YAML anchors and aliases are not supported")
            if isinstance(event, CollectionStartEvent):
                depth += 1
                if depth > MAX_DEPTH:
                    raise ConfigError("configuration exceeds nesting limit")
            elif isinstance(event, CollectionEndEvent):
                depth -= 1
        node = yaml.compose(text, Loader=yaml.SafeLoader)
        if node is None:
            raise ConfigError("configuration is empty")
        _check_keys(node)
        value: object = yaml.safe_load(text)
        return value
    except ConfigError:
        raise
    except (yaml.YAMLError, ValueError, OverflowError, RecursionError):
        raise ConfigError("invalid or unsupported YAML") from None


def _mapping(value: object, allowed: set[str] | None, label: str) -> dict[str, object]:
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise ConfigError(f"{label} must be a mapping")
    result = cast(dict[str, object], value)
    if allowed is not None and set(result) - allowed:
        raise ConfigError(f"{label} contains an unknown field")
    return result


def _string(value: object, label: str, limit: int = 256) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ConfigError(f"{label} must be a nonblank bounded string")
    return value


def _identifier(value: object) -> str:
    result = _string(value, "identifier", 64)
    if re.fullmatch(r"[a-z][a-z0-9_-]*", result) is None:
        raise ConfigError("invalid identifier")
    return result


def _integer(value: object, low: int, high: int, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise ConfigError(f"{label} must be an integer in the supported range")
    return value


def _boolean(value: object, label: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{label} must be boolean")
    return value


def _endpoint(value: object, remote: bool) -> str:
    url = _string(value, "endpoint", 2048)
    invalid_characters = any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url)
    if invalid_characters or "\\" in url:
        raise ConfigError("invalid endpoint")
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        raise ConfigError("invalid endpoint") from None
    if not host or parsed.username is not None or parsed.password is not None:
        raise ConfigError("endpoint must not contain credentials")
    if "?" in url or "#" in url or port == 0:
        raise ConfigError("endpoint must not contain query, fragment or invalid port")
    if host in {"127.0.0.1", "::1"} and parsed.scheme in {"http", "https"}:
        return url
    if remote and parsed.scheme == "https":
        return url
    raise ConfigError("non-loopback endpoints require HTTPS and explicit remote opt-in")


def _agent(value: object) -> AgentConfig:
    data = _mapping(value, {"id", "name", "personality", "personality_file"}, "agent")
    if "personality" in data and "personality_file" in data:
        raise ConfigError("select inline personality or personality_file, not both")
    personality = ""
    path = None
    if "personality" in data:
        personality = _string(data["personality"], "personality", 16384)
    if "personality_file" in data:
        path = _string(data["personality_file"], "personality_file", 512)
        parts = PurePosixPath(path)
        if parts.is_absolute() or ".." in parts.parts or "\\" in path or ":" in path:
            raise ConfigError("personality_file must be a relative, non-traversing path")
        if parts.suffix != ".md":
            raise ConfigError("personality_file must be Markdown")
    return AgentConfig(
        _identifier(data.get("id")), _string(data.get("name"), "name"), personality, path
    )


def _parameters(value: object) -> tuple[tuple[str, int | float], ...]:
    ranges = {"temperature": (0.0, 2.0), "top_p": (0.0, 1.0), "repeat_penalty": (0.1, 3.0)}
    data = _mapping(value, set(ranges) | {"num_ctx"}, "parameters")
    result: list[tuple[str, int | float]] = []
    for key, raw in sorted(data.items()):
        if key == "num_ctx":
            result.append((key, _integer(raw, 256, 1048576, key)))
        else:
            low, high = ranges[key]
            if not isinstance(raw, (int, float)) or isinstance(raw, bool):
                raise ConfigError("generation parameter must be numeric")
            if not low <= raw <= high or not math.isfinite(raw):
                raise ConfigError("generation parameter outside supported range")
            result.append((key, raw))
    return tuple(result)


def _inference(value: object) -> InferenceConfig:
    fields = {"provider", "endpoint", "model", "parameters", "allow_remote"}
    data = _mapping(value, fields, "inference")
    provider = _string(data.get("provider"), "provider")
    if provider != "ollama":
        raise ConfigError("unsupported inference provider")
    remote = _boolean(data.get("allow_remote", False), "allow_remote")
    return InferenceConfig(
        provider,
        _endpoint(data.get("endpoint"), remote),
        _string(data.get("model"), "model"),
        _parameters(data.get("parameters", {})),
        remote,
    )


def _servers(value: object) -> tuple[ServerConfig, ...]:
    result: list[ServerConfig] = []
    for key, raw in sorted(_mapping(value, None, "mcp_servers").items()):
        server_id = _identifier(key)
        data = _mapping(raw, {"url", "transport", "allow_remote"}, "server")
        if data.get("transport") != "streamable_http":
            raise ConfigError("unsupported MCP transport")
        remote = _boolean(data.get("allow_remote", False), "allow_remote")
        result.append(
            ServerConfig(server_id, _endpoint(data.get("url"), remote), allow_remote=remote)
        )
    return tuple(result)


def _grants(value: object, servers: tuple[ServerConfig, ...]) -> tuple[Grant, ...]:
    result: list[Grant] = []
    known = {server.id for server in servers}
    for key, raw in sorted(_mapping(value, None, "grants").items()):
        if key not in known:
            raise ConfigError("grant refers to an unknown server")
        data = _mapping(raw, {"allow", "approval"}, "grant")
        tools = data.get("allow", [])
        if not isinstance(tools, list):
            raise ConfigError("grant allow must be a list")
        names: list[str] = []
        for tool in tools:
            name = _string(tool, "tool name", 128)
            if any(char in name for char in "*?[]") or any(char.isspace() for char in name):
                raise ConfigError("grants require exact tool names, not patterns")
            if name in names:
                raise ConfigError("duplicate tool grant")
            names.append(name)
        approval = _string(data.get("approval", "required"), "approval")
        if approval not in {"required", "read_only"}:
            raise ConfigError("unsupported approval mode")
        result.append(Grant(key, tuple(names), approval))
    return tuple(result)


def _execution(value: object) -> ExecutionConfig:
    limits = {
        "max_tool_calls": (0, 100),
        "max_duration_seconds": (1, 3600),
        "max_consecutive_errors": (1, 20),
        "max_result_bytes": (1, 1048576),
        "request_timeout_seconds": (1, 300),
        "max_tokens": (1, 32768),
    }
    data = _mapping(value, set(limits), "execution")
    defaults = ExecutionConfig()
    values = {
        key: _integer(data.get(key, getattr(defaults, key)), *bounds, key)
        for key, bounds in limits.items()
    }
    if values["request_timeout_seconds"] > values["max_duration_seconds"]:
        raise ConfigError("request timeout exceeds run duration")
    return ExecutionConfig(**values)


def parse_config(text: str) -> RuntimeConfig:
    """Parse one bounded YAML document; no credential resolution or dispatch."""
    keys = {"version", "agent", "inference", "mcp_servers", "grants", "execution"}
    data = _mapping(_decode(text), keys, "configuration")
    version = _integer(data.get("version"), 1, 1, "version")
    servers = _servers(data.get("mcp_servers", {}))
    return RuntimeConfig(
        version,
        _agent(data.get("agent")),
        _inference(data.get("inference")),
        servers,
        _grants(data.get("grants", {}), servers),
        _execution(data.get("execution", {})),
    )


def load_config(path: Path) -> RuntimeConfig:
    """Read at most MAX_BYTES+1 bytes from an operator-selected local file."""
    try:
        with path.open("rb") as source:
            raw = source.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ConfigError("configuration exceeds byte limit")
        return parse_config(raw.decode("utf-8"))
    except (OSError, UnicodeError):
        raise ConfigError("cannot read UTF-8 configuration") from None
