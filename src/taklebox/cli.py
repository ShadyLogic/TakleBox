"""Operator CLI: validate, explicit loopback discovery, offline fixture demo."""

import argparse
import asyncio
import json
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from uuid import uuid4

from taklebox import __version__
from taklebox.config import ConfigError, load_config


async def _discover(path: Path, server_id: str) -> dict[str, object]:
    from taklebox.core.contracts import OperationContext
    from taklebox.core.registry import ToolRegistry
    from taklebox.transports.mcp_http import MCPHTTPTransport

    config = load_config(path)
    server = next((item for item in config.mcp_servers if item.id == server_id), None)
    if server is None:
        raise ConfigError("unknown configured server")
    # No configured grants are promoted into execution authority.
    transport = MCPHTTPTransport(server)
    loop = asyncio.get_running_loop()
    run_id = uuid4().hex
    deadline = loop.time() + min(config.execution.max_duration_seconds, 60)

    def context(label: str) -> OperationContext:
        return OperationContext(
            run_id,
            label,
            min(deadline, loop.time() + config.execution.request_timeout_seconds),
        )

    await transport.connect(context("connect"))
    try:
        registry = ToolRegistry.build(await transport.discover(context("discover")))
    finally:
        # Logical close clears local state; no new network request.
        await transport.close(OperationContext(run_id, "close", loop.time() + 1))
    return {
        "mode": "discovery_only",
        "server_id": server.id,
        "tools": [
            {
                "name": entry.descriptor.ref.name,
                "alias": entry.alias,
                "schema_digest": entry.descriptor.ref.schema_digest,
                "effect": entry.descriptor.effect.value,
            }
            for entry in registry.entries
        ],
        "execution_enabled": False,
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 for success, 1 for runtime failure, 2 for usage errors."""
    parser = argparse.ArgumentParser(
        prog="taklebox", description="Local-first MCP harness (M1 fixture runtime)."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command")
    validate = commands.add_parser("validate", help="Validate a local YAML configuration offline")
    validate.add_argument("config", type=Path)
    discover = commands.add_parser("discover", help="List tools on one configured loopback server")
    discover.add_argument("config", type=Path)
    discover.add_argument("--server", required=True, help="Explicit configured server ID")
    commands.add_parser("demo", help="Run the built-in offline synthetic agent fixture")
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0

    # SDK diagnostics can contain remote data. This CLI emits only selected JSON
    # fields and fixed failure diagnostics, not raw exception or SDK log messages.
    previous_logging = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        if args.command == "validate":
            config = load_config(args.config)
            output: dict[str, object] = {
                "valid": True,
                "version": config.version,
                "server_count": len(config.mcp_servers),
                "grant_count": len(config.grants),
                "execution_enabled": False,
            }
        elif args.command == "discover":
            output = asyncio.run(_discover(args.config, args.server))
        else:
            from taklebox.demo import run_demo

            output = asyncio.run(run_demo())
        print(json.dumps(output, sort_keys=True, ensure_ascii=True))
        return 0 if output.get("stop", "complete") == "complete" else 1
    except KeyboardInterrupt:
        print("taklebox: interrupted", file=sys.stderr)
        return 130
    except ConfigError:
        print("taklebox: invalid configuration or server selection", file=sys.stderr)
        return 1
    except Exception:
        print("taklebox: operation failed", file=sys.stderr)
        return 1
    finally:
        logging.disable(previous_logging)
