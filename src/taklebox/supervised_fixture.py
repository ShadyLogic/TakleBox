"""Offline configuration-driven rehearsal; no provider or transport factory."""

import asyncio
import os
import stat
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from taklebox.config import MAX_BYTES, ConfigError, RuntimeConfig, parse_config
from taklebox.core.budget import BudgetLimits
from taklebox.core.contracts import (
    FinishReason,
    InferenceRequest,
    InferenceResult,
    JsonObject,
    OperationContext,
    ProviderCapabilities,
    ProviderInputAccounting,
    ToolProposal,
)
from taklebox.core.engine import (
    Approver,
    FixtureGrant,
    FixtureTarget,
    _context_size,
    fixture_input_bound,
    run_controlled,
)
from taklebox.core.policy import (
    ActionEffect,
    ActionScope,
    PolicyGrant,
    PolicySnapshot,
    registry_digest,
)
from taklebox.core.registry import ToolRegistry
from taklebox.core.state import StateScope
from taklebox.demo import _DESCRIPTOR, _REF, _DemoTransport
from taklebox.operator_review import review_fixture_action
from taklebox.replay import replay_export
from taklebox.sqlite_state import SQLiteStateStore

DESTINATION = "synthetic-fixture"


def load_fixture_config(path: Path) -> RuntimeConfig:
    """Bound regular configuration read in a trusted directory."""
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ConfigError("invalid fixture configuration")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= MAX_BYTES:
            raise ConfigError("invalid fixture configuration")
        with os.fdopen(fd, "rb", closefd=False) as source:
            raw = source.read(MAX_BYTES + 1)
        if len(raw) != info.st_size:
            raise ConfigError("invalid fixture configuration")
        return parse_config(raw.decode("utf-8"))
    finally:
        os.close(fd)


def _fixture_limits(config: RuntimeConfig, server_id: str) -> BudgetLimits:
    # This command is intentionally incapable of selecting a real backend.
    if (
        config.agent.id != "fixture"
        or config.agent.personality_file is not None
        or config.inference.provider != "ollama"
        or config.inference.model != "fixture-model"
        or config.inference.endpoint != "http://127.0.0.1:11434"
        or config.inference.allow_remote
        or server_id != "fixture"
        or len(config.mcp_servers) != 1
        or len(config.grants) != 1
    ):
        raise ConfigError("only the offline fixture configuration is supported")
    server = config.mcp_servers[0]
    grant = config.grants[0]
    if (
        server.id != server_id
        or server.url != "http://127.0.0.1:8000/mcp"
        or server.allow_remote
        or server.transport != "streamable_http"
        or grant.server_id != server_id
        or grant.allow not in ((), ("lookup",))
    ):
        raise ConfigError("unsupported fixture selection")
    execution = config.execution
    calls = min(execution.max_tool_calls, 1)
    return BudgetLimits(
        max_turns=2,
        max_proposals=calls,
        max_dispatches=calls,
        max_consecutive_errors=execution.max_consecutive_errors,
        max_total_tokens=32768,
        max_output_tokens=min(execution.max_tokens, 256),
        max_result_bytes=execution.max_result_bytes,
        max_duration=min(execution.max_duration_seconds, 60),
        request_timeout=min(execution.request_timeout_seconds, 15),
    )


class _FixtureProvider:
    """Scripted synthetic provider; never uses configured endpoint or model."""

    def __init__(self, alias: str) -> None:
        self.alias = alias
        self.generations = 0

    async def capabilities(self, context: OperationContext) -> ProviderCapabilities:
        return ProviderCapabilities(True)

    async def account_input(self, request: InferenceRequest) -> ProviderInputAccounting:
        size = _context_size(list(request.messages), request.tools) + len(request.options.text)
        return ProviderInputAccounting(True, 32768, fixture_input_bound(size))

    async def generate(self, request: InferenceRequest) -> InferenceResult:
        self.generations += 1
        if self.generations == 1:
            proposal = ToolProposal("fixture-read", self.alias, JsonObject('{"query":"sample"}'))
            return InferenceResult(request.context, FinishReason.TOOL_CALLS, proposals=(proposal,))
        return InferenceResult(request.context, FinishReason.STOP)


async def run_supervised_fixture(
    config: RuntimeConfig,
    server_id: str,
    state_dir: Path,
    *,
    confirm_synthetic: bool,
    approve: Approver = review_fixture_action,
) -> dict[str, object]:
    """Use a new private ledger, exact fixture discovery and the single executor."""
    if confirm_synthetic is not True:
        raise ConfigError("explicit synthetic authorization required")
    limits = _fixture_limits(config, server_id)
    # Never open an existing database, migrate it, or overwrite a prior run.
    state_dir.mkdir(mode=0o700)
    path = state_dir / "ledger.sqlite3"
    loop = asyncio.get_running_loop()
    run_id = uuid4().hex
    deadline = loop.time() + limits.max_duration
    context = OperationContext(run_id, "fixture", deadline)
    transport = _DemoTransport()
    await transport.connect(context)
    try:
        registry = ToolRegistry.build(await transport.discover(context))
        if tuple(entry.descriptor for entry in registry.entries) != (_DESCRIPTOR,):
            raise ConfigError("fixture discovery mismatch")
        provider = _FixtureProvider(registry.entries[0].alias)
        target = FixtureTarget(server_id, DESTINATION, transport, (FixtureGrant(_REF, ("value",)),))
        scope = StateScope(config.agent.id, server_id, DESTINATION)
        # Configured read_only is not a bypass: this rehearsal reviews every call.
        grants: tuple[PolicyGrant, ...] = (PolicyGrant(_REF, DESTINATION, ActionEffect.READ_ONLY),)
        if not config.grants[0].allow:
            grants = ()
        config_version = JsonObject.from_mapping(
            {
                "version": config.version,
                "grant": bool(grants),
                "calls": limits.max_dispatches,
                "output": limits.max_output_tokens,
                "errors": limits.max_consecutive_errors,
                "result": limits.max_result_bytes,
                "duration": limits.max_duration,
                "timeout": limits.request_timeout,
            }
        ).digest()
        with closing(SQLiteStateStore(path)) as store:
            path.chmod(0o600)

            def current() -> tuple[PolicySnapshot, ToolRegistry]:
                return (
                    PolicySnapshot(
                        ActionScope(
                            "fixture-operator",
                            scope.agent_id,
                            run_id,
                            registry_digest(registry),
                            config_version,
                            "fixture-policy-v1",
                            "fixture-integration-v1",
                            str(store.load(scope).version),
                        ),
                        grants,
                    ),
                    registry,
                )

            report = await run_controlled(
                provider,
                target,
                current,
                "Lookup the synthetic sample.",
                context,
                limits,
                input_bound=fixture_input_bound,
                approve=approve,
                approval_ttl=15,
                ledger_store=store,
            )
            encoded = store.export_ledger_run(scope, run_id)
            replay = replay_export(encoded)
            if replay.snapshot != store.load(scope):
                raise ConfigError("fixture replay mismatch")
            return {
                "mode": "offline_supervised_fixture",
                "stop": report.stop.value,
                "run_id": run_id,
                "dispatch_attempts": report.dispatched,
                "fixture_calls": transport.calls,
                "generations": provider.generations,
                "ledger_coverage": report.ledger_coverage.value,
                "replay_verified": True,
                "live_execution_enabled": False,
            }
    finally:
        await transport.close(context)
