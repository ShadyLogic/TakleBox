"""Composed offline worker session and ledger executor regressions."""

import asyncio
import socket
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest

from taklebox.core.budget import BudgetLimits
from taklebox.core.contracts import (
    FinishReason,
    InferenceRequest,
    InferenceResult,
    JsonObject,
    Message,
    OperationContext,
    ProviderInputAccounting,
    RawToolResult,
    Role,
    TokenUsage,
    ToolDescriptor,
    ToolProposal,
    ToolRef,
)
from taklebox.core.engine import (
    FixtureTarget,
    RunCancelled,
    RunReport,
    StopReason,
    fixture_input_bound,
    run_controlled,
)
from taklebox.core.input_accounting import AccountingError, AccountingStop, account_request
from taklebox.core.ledger import EventKind, EventReason
from taklebox.core.ledger_run import LedgerCoverage
from taklebox.core.policy import (
    ActionEffect,
    ActionScope,
    PolicyGrant,
    PolicySnapshot,
    registry_digest,
)
from taklebox.core.registry import ToolRegistry
from taklebox.core.state import StateScope
from taklebox.providers.worker_identity import (
    RunnerIdentity,
    deadline_ns,
    semantic_worker,
    serialize_request,
)
from taklebox.providers.worker_session import SessionError, WorkerLease, WorkerSessionProvider
from taklebox.providers.worker_supervision import CleanupEvidence
from taklebox.providers.worker_transport import PrivateChannel
from taklebox.providers.worker_wire import canonical_body, decode_frame, frame_body_size
from taklebox.sqlite_state import SQLiteStateStore


class Fixture:
    """Same-process socketpair peer, not process containment evidence."""

    def __init__(
        self,
        *,
        window: int = 4096,
        cleanup_failure: bool = False,
        hold_result: bool = False,
        reuse_identity: bool = False,
    ) -> None:
        self.window = window
        self.cleanup_failure = cleanup_failure
        self.hold_result = hold_result
        self.reuse_identity = reuse_identity
        self.leases: list[Peer] = []
        self.evaluated = asyncio.Event()
        self.parsed = 0
        self.requests: list[InferenceRequest] = []

    def factory(self, request: InferenceRequest) -> WorkerLease:
        identity = f"{1 if self.reuse_identity else len(self.leases) + 1:064x}"
        artifact = "a" * 64
        runner = RunnerIdentity(
            identity, artifact, artifact, artifact, artifact, artifact, artifact, artifact
        )
        channel, endpoint = PrivateChannel.pair()
        peer = Peer(self, runner, request, endpoint)
        self.leases.append(peer)
        return WorkerLease(runner.digest(), self.window, channel, peer)

    def render_tokens(self, request: InferenceRequest) -> tuple[int, ...]:
        # Tiny toy renderer only for narrow session state-machine tests.
        return tuple(map(ord, request.messages[0].text))

    def parse(self, request: InferenceRequest, tokens: tuple[int, ...]) -> InferenceResult:
        self.parsed += 1
        assert tokens == (42,)
        assert all(peer.task.done() for peer in self.leases)
        return InferenceResult(request.context, FinishReason.STOP, "fixture")

    def provider(self, context: OperationContext) -> WorkerSessionProvider:
        return WorkerSessionProvider(context, self.factory, self.parse)


class Peer:
    def __init__(
        self,
        fixture: Fixture,
        runner: RunnerIdentity,
        request: InferenceRequest,
        endpoint: socket.socket,
    ) -> None:
        self.fixture = fixture
        self.endpoint = endpoint
        self.owner = runner.digest()
        self.renders = 0
        self.evaluations = 0
        self.events: list[str] = []
        self.closed = False
        loop = asyncio.get_running_loop()
        self.boundary = semantic_worker(
            runner,
            request.context,
            fixture.window,
            request.token_budget,
            self.render,
            self.evaluate,
            clock=lambda: deadline_ns(loop.time()),
        )
        self.task = asyncio.create_task(self.serve())

    def render(self, request: InferenceRequest) -> tuple[int, ...]:
        self.renders += 1
        self.fixture.requests.append(request)
        return self.fixture.render_tokens(request)

    def evaluate(
        self, tokens: tuple[int, ...], reserve: int, abort: Callable[[], bool]
    ) -> tuple[int, ...]:
        assert tokens
        assert reserve > 0
        assert not abort()
        self.evaluations += 1
        self.fixture.evaluated.set()
        return (42,)

    async def read(self, count: int) -> bytes:
        loop = asyncio.get_running_loop()
        buffer = bytearray()
        while len(buffer) < count:
            chunk = await loop.sock_recv(self.endpoint, count - len(buffer))
            if not chunk:
                return b""
            buffer.extend(chunk)
        return bytes(buffer)

    async def serve(self) -> None:
        try:
            while True:
                header = await self.read(4)
                if not header:
                    return
                payload = await self.read(frame_body_size(header))
                if not payload:
                    return
                response = self.boundary.handle(header + payload)
                if self.fixture.hold_result and decode_frame(response)["kind"] == "result":
                    await asyncio.sleep(60)
                await asyncio.get_running_loop().sock_sendall(self.endpoint, response)
        finally:
            self.endpoint.close()
            self.closed = True

    def request_abort(self) -> None:
        self.events.append("abort")
        self.boundary.cancel()
        if not self.task.done():
            self.task.cancel()
        if self.fixture.cleanup_failure:
            raise RuntimeError("fixture cleanup fault")

    def terminate(self) -> None:
        self.events.append("terminate")
        self.task.cancel()

    def kill(self) -> None:
        self.events.append("kill")
        self.task.cancel()

    def observe(self) -> CleanupEvidence:
        # Fixture only: await actual task exit and local descriptor closure.
        if self.task.done():
            if not self.task.cancelled():
                self.task.result()
            # A task cancelled before first entry does not run its finally.
            self.endpoint.close()
            self.closed = True
        done = self.task.done() and self.closed
        return CleanupEvidence(self.owner, done, done, done, done, done)


def context() -> OperationContext:
    return OperationContext("run", "fixture", asyncio.get_running_loop().time() + 5)


def request(ctx: OperationContext, text: str = "abcd") -> InferenceRequest:
    return InferenceRequest(
        replace(ctx, correlation_id="turn:1"), (Message(Role.USER, text),), token_budget=2
    )


def test_repack_and_exact_single_use() -> None:
    async def run() -> None:
        ctx = context()
        fixture = Fixture(window=8)
        async with fixture.provider(ctx) as provider:
            original = request(ctx)
            assert (await account_request(provider, original)).input_tokens == 4
            too_long = request(ctx, "1234567")
            with pytest.raises(AccountingError) as caught:
                await account_request(provider, too_long)
            assert caught.value.reason == AccountingStop.WINDOW
            replacement = request(ctx, "xy")
            assert (await account_request(provider, replacement)).input_tokens == 2
            assert fixture.leases[0].evaluations == 0
            result = await provider.generate(replacement)
            assert result.usage == TokenUsage(2, 1)
            assert fixture.leases[0].evaluations == 1
            assert fixture.leases[0].renders == 3
            with pytest.raises(SessionError):
                await provider.generate(replacement)
        assert len(fixture.leases) == 1
        assert fixture.leases[0].closed

    asyncio.run(run())


def test_stale_equal_copy_disposes_without_evaluation() -> None:
    async def run() -> None:
        ctx = context()
        fixture = Fixture()
        async with fixture.provider(ctx) as provider:
            original = request(ctx)
            await account_request(provider, original)
            with pytest.raises(SessionError):
                await provider.generate(replace(original))
        assert fixture.leases[0].evaluations == 0
        assert fixture.leases[0].closed
        assert fixture.parsed == 0

    asyncio.run(run())


def test_new_turn_requires_fresh_incarnation() -> None:
    async def run() -> None:
        ctx = context()
        fixture = Fixture(reuse_identity=True)
        async with fixture.provider(ctx) as provider:
            original = request(ctx)
            await account_request(provider, original)
            await provider.generate(original)
            second = replace(original, context=replace(original.context, correlation_id="turn:2"))
            with pytest.raises(SessionError):
                await provider.account_input(second)
        assert len(fixture.leases) == 2
        assert fixture.leases[1].renders == 0
        assert all(peer.closed for peer in fixture.leases)

    asyncio.run(run())


def test_abandoned_preparation_disposed_by_run_owner() -> None:
    async def run() -> None:
        ctx = context()
        fixture = Fixture()
        async with fixture.provider(ctx) as provider:
            await account_request(provider, request(ctx))
        assert fixture.leases[0].evaluations == 0
        assert fixture.leases[0].closed
        assert fixture.leases[0].events == ["abort"]

    asyncio.run(run())


def test_cleanup_fault_refuses_result_and_latches_owner() -> None:
    async def run() -> None:
        ctx = context()
        fixture = Fixture(cleanup_failure=True)
        provider = fixture.provider(ctx)
        with pytest.raises(SessionError):
            async with provider:
                original = request(ctx)
                await account_request(provider, original)
                with pytest.raises(SessionError):
                    await provider.generate(original)
                assert provider.blocked
                with pytest.raises(SessionError):
                    await provider.account_input(request(ctx))
        assert len(fixture.leases) == 1
        assert fixture.leases[0].evaluations == 1
        assert fixture.parsed == 0

    asyncio.run(run())


SCHEMA = JsonObject('{"type":"object","properties":{},"additionalProperties":false}')
REF = ToolRef("fixture", "read", SCHEMA.digest())
REGISTRY = ToolRegistry.build((ToolDescriptor(REF, SCHEMA),))
SCOPE = StateScope("agent", "fixture", "target")
OBJECTIVE = "synthetic-objective"
_DEFAULT_LIMITS = BudgetLimits(max_output_tokens=2)


class LedgerFixture(Fixture):
    def render_tokens(self, request: InferenceRequest) -> tuple[int, ...]:
        # One synthetic token per byte of the complete canonical request.
        return tuple(canonical_body(serialize_request(request)))

    def parse(self, request: InferenceRequest, tokens: tuple[int, ...]) -> InferenceResult:
        result = super().parse(request, tokens)
        if self.parsed == 1:
            proposal = ToolProposal("fixture-call", REGISTRY.entries[0].alias, JsonObject())
            return InferenceResult(request.context, FinishReason.TOOL_CALLS, proposals=(proposal,))
        return result


class Transport:
    def __init__(self, fixture: Fixture) -> None:
        self.fixture = fixture
        self.calls = 0

    async def connect(self, context: OperationContext) -> None:
        pass

    async def close(self, context: OperationContext) -> None:
        pass

    async def discover(self, context: OperationContext) -> tuple[ToolDescriptor, ...]:
        return (ToolDescriptor(REF, SCHEMA),)

    async def call(
        self, tool: ToolRef, arguments: JsonObject, context: OperationContext
    ) -> RawToolResult:
        assert all(peer.closed and peer.task.done() for peer in self.fixture.leases)
        self.calls += 1
        return RawToolResult(context, False, structured=JsonObject())


class LedgerRunFixture:
    def __init__(self, store: SQLiteStateStore, fixture: Fixture) -> None:
        self.store = store
        self.fixture = fixture
        self.transport = Transport(fixture)
        self.context = context()
        self.provider = fixture.provider(self.context)
        self.policy = PolicySnapshot(
            ActionScope(
                "operator",
                SCOPE.agent_id,
                self.context.run_id,
                registry_digest(REGISTRY),
                "cfg",
                "pol",
                "int",
                str(store.load(SCOPE).version),
            ),
            (PolicyGrant(REF, SCOPE.destination, ActionEffect.READ_ONLY, True),),
        )

    async def run(self, limits: BudgetLimits = _DEFAULT_LIMITS) -> RunReport:
        async with self.provider:
            return await run_controlled(
                self.provider,
                FixtureTarget(SCOPE.server_id, SCOPE.destination, self.transport),
                lambda: (self.policy, REGISTRY),
                OBJECTIVE,
                self.context,
                limits,
                input_bound=fixture_input_bound,
                ledger_store=self.store,
            )


def test_ledger_dispatch_after_clean_then_fresh_turn(tmp_path: Path) -> None:
    async def run(store: SQLiteStateStore) -> None:
        fixture = LedgerFixture()
        runner = LedgerRunFixture(store, fixture)
        report = await runner.run()
        assert report.stop == StopReason.COMPLETE
        assert report.ledger_coverage == LedgerCoverage.STOPPED
        assert runner.transport.calls == 1
        assert len(fixture.leases) == 2
        assert fixture.parsed == 2
        assert fixture.requests[-1].messages[-1].role == Role.TOOL
        assert all(peer.closed and peer.evaluations == 1 for peer in fixture.leases)
        assert report.budget is not None
        assert report.budget.reserved_input_tokens == sum(
            len(fixture.render_tokens(value)) for value in fixture.requests
        )
        assert report.budget.reserved_output_tokens == 4
        assert store.unresolved(SCOPE) == ()

    store = SQLiteStateStore(tmp_path / "ledger.sqlite3")
    try:
        asyncio.run(run(store))
    finally:
        store.close()


def test_ledger_stale_policy_disposes_before_consume(tmp_path: Path) -> None:
    async def run(store: SQLiteStateStore) -> None:
        fixture = LedgerFixture()
        runner = LedgerRunFixture(store, fixture)
        account = runner.provider.account_input

        async def change(value: InferenceRequest) -> ProviderInputAccounting:
            evidence = await account(value)
            runner.policy = replace(runner.policy, grants=())
            return evidence

        with patch.object(runner.provider, "account_input", side_effect=change):
            report = await runner.run()
        assert report.stop == StopReason.DENIED
        assert runner.transport.calls == fixture.parsed == fixture.leases[0].evaluations == 0
        assert fixture.leases[0].closed
        assert store.query_ledger_events(SCOPE, "run")[-1].reason == EventReason.STALE

    store = SQLiteStateStore(tmp_path / "ledger.sqlite3")
    try:
        asyncio.run(run(store))
    finally:
        store.close()


def test_ledger_budget_refusal_disposes_without_evaluation(tmp_path: Path) -> None:
    async def run(store: SQLiteStateStore) -> None:
        fixture = LedgerFixture()
        runner = LedgerRunFixture(store, fixture)
        report = await runner.run(BudgetLimits(max_total_tokens=2, max_output_tokens=2))
        assert report.stop == StopReason.LIMIT
        assert runner.transport.calls == fixture.parsed == fixture.leases[0].evaluations == 0
        assert fixture.leases[0].closed

    store = SQLiteStateStore(tmp_path / "ledger.sqlite3")
    try:
        asyncio.run(run(store))
    finally:
        store.close()


def test_ledger_expired_result_never_dispatches_or_refunds(tmp_path: Path) -> None:
    async def run(store: SQLiteStateStore) -> None:
        fixture = LedgerFixture(hold_result=True)
        runner = LedgerRunFixture(store, fixture)
        report = await runner.run(BudgetLimits(max_output_tokens=2, request_timeout=1))
        assert report.stop == StopReason.TIMEOUT
        assert fixture.leases[0].evaluations == 1
        assert fixture.leases[0].closed
        assert runner.transport.calls == fixture.parsed == 0
        assert report.budget is not None
        expected = len(fixture.render_tokens(fixture.requests[0]))
        assert report.budget.reserved_input_tokens == expected
        assert report.budget.reserved_output_tokens == 2
        events = store.query_ledger_events(SCOPE, "run")
        assert EventKind.PROPOSED not in {event.kind for event in events}

    store = SQLiteStateStore(tmp_path / "ledger.sqlite3")
    try:
        asyncio.run(run(store))
    finally:
        store.close()


def test_ledger_cancel_after_consume_never_dispatches_or_refunds(tmp_path: Path) -> None:
    async def run(store: SQLiteStateStore) -> None:
        fixture = LedgerFixture(hold_result=True)
        runner = LedgerRunFixture(store, fixture)
        task = asyncio.create_task(runner.run())
        await asyncio.wait_for(fixture.evaluated.wait(), timeout=2)
        task.cancel()
        with pytest.raises(RunCancelled) as caught:
            await task
        assert caught.value.report.stop == StopReason.CANCELLED
        assert fixture.leases[0].evaluations == 1
        assert fixture.leases[0].closed
        assert runner.transport.calls == fixture.parsed == 0
        assert caught.value.report.budget is not None
        assert caught.value.report.budget.reserved_input_tokens == len(
            fixture.render_tokens(fixture.requests[0])
        )
        assert caught.value.report.budget.reserved_output_tokens == 2

    store = SQLiteStateStore(tmp_path / "ledger.sqlite3")
    try:
        asyncio.run(run(store))
    finally:
        store.close()


def test_ledger_cleanup_failure_blocks_before_parser_or_dispatch(tmp_path: Path) -> None:
    async def run(store: SQLiteStateStore) -> None:
        fixture = LedgerFixture(cleanup_failure=True)
        runner = LedgerRunFixture(store, fixture)
        with pytest.raises(SessionError):
            await runner.run()
        assert runner.provider.blocked
        assert fixture.leases[0].evaluations == 1
        assert fixture.leases[0].closed
        assert runner.transport.calls == fixture.parsed == 0
        events = store.query_ledger_events(SCOPE, "run")
        assert events[-1].kind == EventKind.RUN_STOPPED
        assert EventKind.PROPOSED not in {event.kind for event in events}

    store = SQLiteStateStore(tmp_path / "ledger.sqlite3")
    try:
        asyncio.run(run(store))
    finally:
        store.close()


def test_competing_consume_closes_acceptance_without_retry() -> None:
    async def run() -> None:
        ctx = context()
        fixture = Fixture(hold_result=True)
        async with fixture.provider(ctx) as provider:
            original = request(ctx)
            await account_request(provider, original)
            task = asyncio.create_task(provider.generate(original))
            try:
                await asyncio.wait_for(fixture.evaluated.wait(), timeout=2)
                with pytest.raises(SessionError):
                    await provider.generate(original)
                with pytest.raises(SessionError):
                    await task
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        assert fixture.leases[0].evaluations == 1
        assert fixture.leases[0].closed
        assert fixture.parsed == 0

    asyncio.run(run())
