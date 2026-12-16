"""Operator CLI: validate, loopback discovery, offline demo and replay."""

import argparse
import asyncio
import json
import logging
import os
import stat
import sys
import tempfile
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


def _replay(path: Path) -> str:
    """Read a bounded canonical export from an operator-selected regular file."""
    from taklebox.core.ledger import MAX_EXPORT_BYTES
    from taklebox.replay import replay_export

    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("invalid replay input")
    # Reject final-component links and avoid blocking on a substituted FIFO.
    # The operator must supply a trusted, quiescent local directory/file.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= MAX_EXPORT_BYTES:
            raise ValueError("invalid replay input")
        with os.fdopen(fd, "rb", closefd=False) as source:
            encoded = source.read(MAX_EXPORT_BYTES + 1)
        if len(encoded) != info.st_size or len(encoded) > MAX_EXPORT_BYTES:
            raise ValueError("invalid replay input")
    finally:
        os.close(fd)
    return replay_export(encoded.decode("ascii")).report


def _ledger(args: argparse.Namespace) -> str:
    from taklebox.core.state import StateScope
    from taklebox.replay import replay_export
    from taklebox.sqlite_state import read_ledger_export

    scope = StateScope(args.agent, args.server, args.destination)
    if args.ledger_command == "recover":
        from taklebox.ledger_operator import recover_database

        result = recover_database(
            args.database,
            scope,
            args.backup_dir,
            confirm_exclusive=args.confirm_exclusive,
            apply=args.apply,
        )
        return json.dumps(result, sort_keys=True)
    if args.ledger_command == "reconcile":
        from taklebox.ledger_operator import reconcile_database

        result = reconcile_database(
            args.database,
            scope,
            args.backup_dir,
            args.review,
            confirm_exclusive=args.confirm_exclusive,
            confirm_reviewed=args.confirm_reviewed,
            apply=args.apply,
        )
        return json.dumps(result, sort_keys=True)
    encoded = read_ledger_export(args.database, scope, args.run_id)
    if args.ledger_command == "inspect":
        return replay_export(encoded).report
    destination: Path = args.output
    # Sensitive evidence stays in a private, create-only file, not stdout.
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        stage = Path(directory) / "export.json"
        stage.touch(mode=0o600, exist_ok=False)
        stage.write_bytes(encoded.encode("ascii"))
        os.link(stage, destination)
    return json.dumps({"exported": True, "format_version": 1}, sort_keys=True)


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 for success, 1 for runtime failure, 2 for usage errors."""
    parser = argparse.ArgumentParser(
        prog="taklebox", description="Local-first MCP harness (offline operator tools)."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command")
    validate = commands.add_parser("validate", help="Validate a local YAML configuration offline")
    validate.add_argument("config", type=Path)
    discover = commands.add_parser("discover", help="List tools on one configured loopback server")
    discover.add_argument("config", type=Path)
    discover.add_argument("--server", required=True, help="Explicit configured server ID")
    commands.add_parser("demo", help="Run the built-in offline synthetic agent fixture")
    supervised = commands.add_parser("supervise-fixture", help="Rehearse offline operator review")
    supervised.add_argument("config", type=Path)
    supervised.add_argument("--server", required=True)
    supervised.add_argument("--state-dir", required=True, type=Path)
    supervised.add_argument("--confirm-synthetic", required=True, action="store_true")
    replay = commands.add_parser("replay", help="Replay a canonical local run export offline")
    replay.add_argument("export", type=Path)
    ledger = commands.add_parser("ledger", help="Offline tools for a closed local ledger")
    ledger_commands = ledger.add_subparsers(dest="ledger_command", required=True)
    inspect = ledger_commands.add_parser("inspect", help="Print a sanitized historical report")
    export = ledger_commands.add_parser("export", help="Write a fresh private canonical export")
    recover = ledger_commands.add_parser("recover", help="Conservatively recover pending evidence")
    reconcile = ledger_commands.add_parser("reconcile", help="Apply reviewed application evidence")
    for command in (inspect, export, recover, reconcile):
        command.add_argument("database", type=Path)
        command.add_argument("--agent", required=True)
        command.add_argument("--server", required=True)
        command.add_argument("--destination", required=True)
    for command in (inspect, export):
        command.add_argument("--run-id", required=True)
    export.add_argument("--output", required=True, type=Path)
    for command in (recover, reconcile):
        command.add_argument("--backup-dir", required=True, type=Path)
        command.add_argument("--confirm-exclusive", required=True, action="store_true")
        command.add_argument("--apply", required=True, action="store_true")
    reconcile.add_argument("--review", required=True, type=Path)
    reconcile.add_argument("--confirm-reviewed", required=True, action="store_true")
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
        elif args.command == "supervise-fixture":
            from taklebox.supervised_fixture import load_fixture_config, run_supervised_fixture

            output = asyncio.run(
                run_supervised_fixture(
                    load_fixture_config(args.config),
                    args.server,
                    args.state_dir,
                    confirm_synthetic=args.confirm_synthetic,
                )
            )
        elif args.command == "replay":
            print(_replay(args.export))
            return 0
        elif args.command == "ledger":
            print(_ledger(args))
            return 0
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
