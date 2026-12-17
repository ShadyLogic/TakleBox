"""Run-owned worker adapter; not registered as a live inference provider."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Protocol, Self

from taklebox.core.contracts import (
    InferenceRequest,
    InferenceResult,
    JsonMapping,
    OperationContext,
    ProviderCapabilities,
    ProviderInputAccounting,
    TokenUsage,
)
from taklebox.providers.worker_admission import MAX_PREPARATIONS, MAX_WINDOW, AdmissionTicket
from taklebox.providers.worker_boundary import ClientResultGate
from taklebox.providers.worker_identity import deadline_ns, serialize_request, validate_preparation
from taklebox.providers.worker_supervision import CleanupState, CleanupSupervisor, OwnedWorker
from taklebox.providers.worker_watchdog import watch_cleanup
from taklebox.providers.worker_wire import VERSION, encode_frame, request_digest, ticket_fields


class SessionError(RuntimeError):
    """Sanitized refusal; never include frame, request or model data."""

    def __init__(self) -> None:
        super().__init__("worker session unavailable")


class WorkerChannel(Protocol):
    async def exchange(self, message: JsonMapping, deadline: float) -> JsonMapping: ...

    def close(self) -> None: ...


@dataclass(frozen=True, slots=True)
class WorkerLease:
    """Trusted factory-owned binding; not OS containment or artifact attestation."""

    runner_digest: str
    window: int
    channel: WorkerChannel
    driver: OwnedWorker

    def __post_init__(self) -> None:
        if (
            type(self.runner_digest) is not str
            or re.fullmatch(r"[0-9a-f]{64}", self.runner_digest) is None
            or type(self.window) is not int
            or not 1 <= self.window <= MAX_WINDOW
        ):
            raise SessionError()


class RemoteOwner(Protocol):
    """One independent escalation authority. This endpoint only requests stop."""

    @property
    def state(self) -> CleanupState: ...
    def stop(self) -> None: ...
    async def completion(self) -> CleanupState: ...


@dataclass(frozen=True, slots=True)
class ManagedLease:
    runner_digest: str
    window: int
    channel: WorkerChannel
    owner: RemoteOwner

    def __post_init__(self) -> None:
        if (
            type(self.runner_digest) is not str
            or not re.fullmatch(r"[0-9a-f]{64}", self.runner_digest)
            or type(self.window) is not int
            or not 1 <= self.window <= MAX_WINDOW
        ):
            raise SessionError()


type Factory = Callable[[InferenceRequest], WorkerLease | Awaitable[ManagedLease]]


class _Turn:
    def __init__(
        self, request: InferenceRequest, lease: WorkerLease | ManagedLease, session_deadline: float
    ) -> None:
        self.context = request.context
        self.reserve = request.token_budget
        self.lease = lease
        self.sequence = 0
        self.ready: InferenceRequest | None = None
        self.ticket: AdmissionTicket | None = None
        self.result_gate: ClientResultGate | None = None
        self.closed = False
        loop = asyncio.get_running_loop()

        def clock() -> int:
            return deadline_ns(loop.time())

        self.clock = clock
        self.supervisor: CleanupSupervisor | RemoteOwner
        if isinstance(lease, ManagedLease):
            self.supervisor = lease.owner
            self.watcher = asyncio.create_task(lease.owner.completion())
        else:
            self.supervisor = CleanupSupervisor(
                lease.runner_digest,
                deadline_ns(request.context.deadline),
                deadline_ns(session_deadline),
                lease.driver,
                self.close_results,
                lease.channel.close,
                clock=clock,
            )
            self.watcher = asyncio.create_task(watch_cleanup(self.supervisor))

    def stop(self) -> None:
        self.close_results()
        self.supervisor.stop()

    def close_results(self) -> None:
        self.closed = True
        self.ready = None
        self.ticket = None
        if self.result_gate is not None:
            self.result_gate.cancel()

    def check(self) -> None:
        task = asyncio.current_task()
        if task is not None and task.cancelling():
            raise asyncio.CancelledError
        if self.clock() >= deadline_ns(self.context.deadline):
            raise TimeoutError
        if self.closed or self.supervisor.state != CleanupState.ACTIVE:
            raise SessionError()

    async def exchange(self, message: JsonMapping) -> JsonMapping:
        self.check()
        # The watchdog may cancel this exchange without cancelling its caller.
        task = asyncio.create_task(self.lease.channel.exchange(message, self.context.deadline))
        try:
            result = await task
        except asyncio.CancelledError:
            self.check()
            raise SessionError() from None
        except Exception:
            self.check()
            raise SessionError() from None
        self.check()
        return result

    async def account(self, request: InferenceRequest) -> ProviderInputAccounting:
        self.check()
        self.ready = None
        self.ticket = None
        if (
            request.context != self.context
            or request.token_budget != self.reserve
            or self.sequence >= MAX_PREPARATIONS
        ):
            raise SessionError()
        self.sequence += 1
        response = await self.exchange(
            {"kind": "prepare", "version": VERSION, "request": serialize_request(request)}
        )
        ticket = validate_preparation(
            response, request, self.lease.runner_digest, self.lease.window, self.sequence
        )
        self.check()
        if ticket is None:
            count = response["input_tokens"]
            if type(count) is not int:
                raise SessionError()
            return ProviderInputAccounting(True, self.lease.window, count)
        self.ready = request
        self.ticket = ticket
        return ProviderInputAccounting(True, ticket.window, ticket.input_tokens)

    async def consume(self, request: InferenceRequest) -> tuple[AdmissionTicket, tuple[int, ...]]:
        self.check()
        ticket = self.ticket
        if (
            self.ready is not request
            or ticket is None
            or ticket.request_digest != request_digest(serialize_request(request))
        ):
            raise SessionError()
        self.ready = None
        self.ticket = None
        gate = ClientResultGate(ticket, clock=self.clock)
        self.result_gate = gate
        response = await self.exchange(
            {"kind": "consume", "version": VERSION, "ticket": ticket_fields(ticket)}
        )
        tokens = gate.accept(encode_frame(response))
        self.check()
        return ticket, tokens

    async def dispose(self) -> CleanupState:
        """Close synchronously, then retain cleanup across repeated cancellation."""
        self.stop()
        cancelled = False
        while True:
            try:
                state = await asyncio.shield(self.watcher)
                break
            except asyncio.CancelledError:
                if self.watcher.cancelled():
                    state = CleanupState.BLOCKED
                    break
                cancelled = True
            except Exception:
                state = CleanupState.BLOCKED
                break
        if cancelled:
            raise asyncio.CancelledError
        return state


class WorkerSessionProvider:
    """Explicit single-run owner for synthetic, trusted worker factories.

    No ordinary provider selection. The factory must be nonblocking,
    own partial-failure cleanup, and transfer exactly one fresh isolated lease
    per turn. The parser is trusted local code, not an authority to dispatch.
    Only the existing ledger-controlled path may use this adapter.
    """

    def __init__(
        self,
        context: OperationContext,
        factory: Factory,
        parse: Callable[[InferenceRequest, tuple[int, ...]], InferenceResult],
    ) -> None:
        deadline_ns(context.deadline)
        self._context = context
        self._factory = factory
        self._parse = parse
        self._active: _Turn | None = None
        self._acquiring: asyncio.Future[ManagedLease] | None = None
        self._settled: asyncio.Future[None] | None = None
        self._used: set[str] = set()
        self._turns: set[str] = set()
        self._entered = False
        self._closed = False
        self._busy = False
        self._blocked = False

    @property
    def blocked(self) -> bool:
        return self._blocked

    async def __aenter__(self) -> Self:
        if self._entered or self._closed:
            raise SessionError()
        remaining = self._context.deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise TimeoutError
        if remaining > 900:
            raise SessionError()
        self._entered = True
        return self

    async def __aexit__(self, *exc: object) -> None:
        try:
            await self.close()
        except SessionError:
            # Retain the sticky block, but preserve an in-flight cancellation.
            if len(exc) != 3 or not isinstance(exc[1], asyncio.CancelledError):
                raise

    def _check(self, context: OperationContext) -> None:
        task = asyncio.current_task()
        if task is not None and task.cancelling():
            raise asyncio.CancelledError
        if (
            not self._entered
            or self._closed
            or self._blocked
            or context.run_id != self._context.run_id
            or context.deadline > self._context.deadline
        ):
            raise SessionError()
        if asyncio.get_running_loop().time() >= context.deadline:
            raise TimeoutError

    def _close_gate(self) -> None:
        if not self._closed and self._acquiring is not None:
            pending = self._acquiring
            if not isinstance(pending, asyncio.Task) or not pending.cancelling():
                pending.cancel()
        self._closed = True

    def _begin(self, context: OperationContext) -> None:
        try:
            if self._busy:
                raise SessionError()
            self._check(context)
        except BaseException:
            self._close_gate()
            if self._active is not None:
                self._active.stop()
            raise
        self._busy = True

    async def _dispose(self) -> None:
        turn = self._active
        if turn is None:
            return
        try:
            state = await turn.dispose()
            if state != CleanupState.CLEAN or turn.supervisor.state != CleanupState.CLEAN:
                self._blocked = True
                raise SessionError()
        except BaseException:
            if turn.supervisor.state != CleanupState.CLEAN:
                self._blocked = True
            raise
        finally:
            self._active = None

    async def close(self) -> None:
        self._close_gate()
        # The accounting task owns the handoff, including any lease that
        # won a cancellation race. Join it through disposal before returning.
        settled = self._settled
        cancelled = False
        if settled is not None:
            while not settled.done():
                try:
                    await asyncio.shield(settled)
                except asyncio.CancelledError:
                    cancelled = True
        await self._dispose()
        if cancelled:
            raise asyncio.CancelledError
        if self._blocked:
            raise SessionError()

    async def capabilities(self, context: OperationContext) -> ProviderCapabilities:
        self._check(context)
        # No preflight-free or cached assertion of current native context.
        return ProviderCapabilities(True)

    def _finish_handoff(self) -> None:
        if self._settled is not None:
            self._settled.set_result(None)
            self._settled = None

    async def _handoff(
        self, request: InferenceRequest, acquisition: Awaitable[ManagedLease]
    ) -> ManagedLease:
        self._settled = asyncio.get_running_loop().create_future()
        pending = asyncio.ensure_future(acquisition)
        self._acquiring = pending
        try:
            async with asyncio.timeout_at(request.context.deadline):
                try:
                    return await pending
                except asyncio.CancelledError:
                    # Cancellation can win the wakeup after a successful factory.
                    # Adopt that lease for disposal, never for accounting.
                    if pending.done() and not pending.cancelled() and pending.exception() is None:
                        self._active = _Turn(request, pending.result(), self._context.deadline)
                    caller = asyncio.current_task()
                    if self._closed and caller and not caller.cancelling():
                        raise SessionError() from None
                    raise
        finally:
            self._acquiring = None

    async def account_input(self, request: InferenceRequest) -> ProviderInputAccounting:
        self._begin(request.context)
        try:
            serialize_request(request)
            if self._active is None:
                if request.context.correlation_id in self._turns:
                    raise SessionError()
                self._turns.add(request.context.correlation_id)
                try:
                    acquisition = self._factory(request)
                    lease: WorkerLease | ManagedLease
                    if isinstance(acquisition, WorkerLease):
                        lease = acquisition
                    else:
                        lease = await self._handoff(request, acquisition)
                    self._active = _Turn(request, lease, self._context.deadline)
                except BaseException:
                    # Factory owns partial acquisition failures. Never retry.
                    self._blocked = True
                    raise
                self._check(request.context)
                if lease.runner_digest in self._used:
                    raise SessionError()
                self._used.add(lease.runner_digest)
                self._finish_handoff()
            turn = self._active
            if turn is None:
                raise SessionError()
            return await turn.account(request)
        except asyncio.CancelledError:
            self._closed = True
            try:
                await self._dispose()
            except SessionError:
                # Keep the cleanup block latched and preserve caller cancellation.
                pass
            raise
        except BaseException:
            self._closed = True
            await self._dispose()
            raise
        finally:
            self._busy = False
            self._finish_handoff()

    async def generate(self, request: InferenceRequest) -> InferenceResult:
        self._begin(request.context)
        try:
            if self._active is None:
                raise SessionError()
            ticket, tokens = await self._active.consume(request)
            # No proposal escapes before cleanup of this exact incarnation.
            await self._dispose()
            self._check(request.context)
            result = self._parse(request, tokens)
            if not isinstance(result, InferenceResult) or result.context != request.context:
                raise SessionError()
            self._check(request.context)
            return replace(result, usage=TokenUsage(ticket.input_tokens, len(tokens)))
        except asyncio.CancelledError:
            self._closed = True
            try:
                await self._dispose()
            except SessionError:
                # Keep the cleanup block latched and preserve caller cancellation.
                pass
            raise
        except BaseException:
            self._closed = True
            await self._dispose()
            raise
        finally:
            self._busy = False
