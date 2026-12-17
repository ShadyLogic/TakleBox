"""Real socket, lease and policy composition. No service, namespace or cgroup launch."""

import asyncio
import os
import socket
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, Mock, patch

import pytest

from taklebox.core.contracts import (
    FinishReason,
    InferenceRequest,
    InferenceResult,
    Message,
    OperationContext,
    Role,
)
from taklebox.providers.worker_cgroup import (
    ContainmentError,
    Profile,
    _manager_fields,
    _validate_manager_reply,
)
from taklebox.providers.worker_identity import semantic_worker
from taklebox.providers.worker_incident import IncidentLease
from taklebox.providers.worker_managed import ServiceFactory, ServiceOwner, packet, unit_command
from taklebox.providers.worker_owner import HEARTBEAT_NS, OwnerError
from taklebox.providers.worker_payload import Case, identity
from taklebox.providers.worker_runtime import ProcessWorker, workload
from taklebox.providers.worker_service import (
    PING,
    PONG,
    READY,
    Challenge,
    Spec,
    boot_ns,
    send,
    supervise,
)
from taklebox.providers.worker_session import ManagedLease, SessionError, WorkerSessionProvider
from taklebox.providers.worker_supervision import CleanupEvidence, CleanupState
from taklebox.providers.worker_wire import frame_body_size

OWNER = "e" * 64


def request() -> InferenceRequest:
    ctx = OperationContext("run", "turn", time.monotonic() + 3.0)
    return InferenceRequest(ctx, (Message(Role.USER, "synthetic"),), token_budget=2)


def spec_for(path: Path, req: InferenceRequest) -> Spec:
    work = int(req.context.deadline * 1e9)
    return Spec(
        OWNER,
        path,
        path.stat().st_dev,
        path.stat().st_ino,
        work,
        work + 5_000_000_000,
        boot_ns() + 8_000_000_000,
        "a" * 64,
        Profile.SMOKE,
        Case.TURN,
    )


@contextmanager
def pair() -> Iterator[tuple[socket.socket, socket.socket]]:
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with a, b:
        a.setblocking(False)
        b.setblocking(False)
        yield a, b


@pytest.mark.parametrize("bad", ["old", "future", "mismatch", "truncated", "replay", "late"])
def test_fresh_heartbeat_only(bad: str) -> None:
    with pair() as (a, b):
        gate = Challenge()
        now = 10**9
        gate.issue(a, now)
        gate.issue(a, now + 1)
        ping = b.recv(100)
        assert ping.startswith(PING)
        with pytest.raises(BlockingIOError):
            b.recv(10)
        stamp = now + {"old": -1, "future": 2}.get(bad, 0)
        response = PONG + ping[4:] + stamp.to_bytes(8)
        if bad == "mismatch":
            response = response[:-9] + bytes([response[-9] ^ 1]) + response[-8:]
        if bad == "truncated":
            response = response[:-1]
        if bad == "replay":
            assert gate.accept(response, now + 1) == stamp
        with pytest.raises(OwnerError):
            gate.accept(response, now + (HEARTBEAT_NS if bad == "late" else 1))


def test_scm_rights_only_on_ready() -> None:
    with pair() as (a, b), socket.socket() as extra:
        socket.send_fds(a, [PING], [extra.fileno()])
        with pytest.raises(OwnerError):
            packet(b)
        send(a, READY)
        with pytest.raises(OwnerError):
            packet(b)
        send(a, b"x" * 129)
        with pytest.raises(OwnerError):
            packet(b)


@pytest.mark.parametrize("profile", list(Profile))
def test_fixed_unit_profile(tmp_path: Path, profile: Profile) -> None:
    with patch("os.sched_getaffinity", return_value={1, 2, 3, 4}):
        cmd = unit_command(OWNER, profile, tmp_path)
    assert "--property=MemorySwapMax=0" in cmd
    assert f"--property=MemoryMax={profile.outer.memory}" in cmd
    assert "--property=KillMode=control-group" in cmd
    assert "--property=NoNewPrivileges=yes" in cmd
    assert "--property=Restart=no" in cmd and "--expand-environment=no" in cmd
    expected = _manager_fields("unit", "group", 1, profile)
    raw = (
        "DelegateControllers=cpu pids memory\n" + "\n".join(f"{k}={v}" for k, v in expected.items())
    ).encode()
    _validate_manager_reply(raw, "unit", "group", 1, profile)
    if profile != Profile.SMOKE:
        assert "--property=WatchdogSec=2s" in cmd
        with pytest.raises(ContainmentError):
            _validate_manager_reply(raw, "unit", "group", 1)
        with pytest.raises(ContainmentError):
            _validate_manager_reply(
                raw.replace(b"WatchdogUSec=2s", b"WatchdogUSec=0"), "unit", "group", 1, profile
            )


def test_fixed_read_only_imports() -> None:
    with patch("os.readlink", return_value="ns"):
        argv = workload(OWNER, Case.TURN, 1, "a" * 64, Profile.SMOKE)
    assert "--bind" not in argv and "--unshare-net" in argv
    assert all(x.endswith(".py") for x in argv if x.startswith("/worker/"))
    assert not any("site-packages" in x or "worker_service.py" in x for x in argv)


class Simulated:
    def __init__(self, stream: socket.socket):
        self.stream = stream
        self.child = Mock()
        self.child.reap_if_exited.return_value = False
        self.verified = False
        self.ready = False
        self.released = 0
        self.sample = 0
        self.aborts = 0
        self.metrics = (1, 2, 3, 4, 5, 6, 7)

    def release(self) -> None:
        self.released = time.monotonic_ns()

    def startup(self) -> bool:
        self.ready = True
        self.sample = time.monotonic_ns()
        return True

    def request_abort(self) -> None:
        self.aborts += 1
        self.stream.shutdown(socket.SHUT_RDWR)

    def observe(self) -> CleanupEvidence:
        self.verified = True
        return CleanupEvidence(OWNER, True, True, True, True, True)


async def responder(peer: socket.socket, req: InferenceRequest) -> None:
    gate = semantic_worker(
        identity(OWNER, Case.TURN), req.context, 4096, 2, lambda r: (1, 2), lambda t, n, a: (42,)
    )
    peer.setblocking(False)
    loop = asyncio.get_running_loop()
    for _ in range(2):
        header = await loop.sock_recv(peer, 4)
        body = await loop.sock_recv(peer, frame_body_size(header))
        await loop.sock_sendall(peer, gate.handle(header + body))
    assert await loop.sock_recv(peer, 1) == b""


@pytest.mark.parametrize("fault", ["none", "collection", "exit", "cancellation"])
def test_one_real_watchdog_through_session(tmp_path: Path, fault: str) -> None:
    tmp_path.chmod(0o700)

    async def run() -> None:
        req = request()
        spec = spec_for(tmp_path, req)
        ctx = replace(req.context, deadline=req.context.deadline + 5)
        parsed: list[bool] = []
        with pair() as (a, b):
            data, peer = socket.socketpair()
            driver = Simulated(data)

            def owner_loop() -> None:
                lease = IncidentLease(tmp_path, OWNER)
                try:
                    supervise(spec, b, lease, cast(ProcessWorker, driver))
                finally:
                    lease.close()
                    b.close()

            def parse(r: InferenceRequest, tokens: tuple[int, ...]) -> InferenceResult:
                assert tokens == (42,) and driver.aborts == 1
                assert not list(tmp_path.iterdir())
                parsed.append(True)
                return InferenceResult(r.context, FinishReason.STOP, "done")

            entered = asyncio.Event()
            finish = asyncio.Event()

            async def collection(s: Spec) -> None:
                assert spec == s
                entered.set()
                if fault == "collection":
                    raise OwnerError()
                if fault == "cancellation":
                    await finish.wait()

            with data, peer, patch("taklebox.providers.worker_managed.collected", collection):
                proc = Mock(wait=AsyncMock(return_value=int(fault == "exit")))
                proxy = ServiceOwner(spec, a, proc)

                async def factory(r: InferenceRequest) -> ManagedLease:
                    await proxy.ready.wait()
                    assert proxy.channel is not None
                    return ManagedLease(
                        identity(OWNER, Case.TURN).digest(), 4096, proxy.channel, proxy
                    )

                service = asyncio.create_task(asyncio.to_thread(owner_loop))
                worker = asyncio.create_task(responder(peer, req))
                provider = WorkerSessionProvider(ctx, factory, parse)
                try:
                    async with provider:
                        await provider.account_input(req)
                        task = asyncio.create_task(provider.generate(req))
                        if fault == "cancellation":
                            await asyncio.wait_for(entered.wait(), 2)
                            task.cancel()
                            await asyncio.sleep(0)
                            task.cancel()
                            finish.set()
                            with pytest.raises(asyncio.CancelledError):
                                await task
                        else:
                            await task
                except SessionError:
                    assert fault in ("collection", "exit") and provider.blocked
                await asyncio.gather(service, worker)
                assert driver.aborts == 1 and bool(parsed) == (fault == "none")
                assert (proxy.state == CleanupState.CLEAN) == (fault in ("none", "cancellation"))

    asyncio.run(run())


def test_factory_refuses_reserved_cleanup_overlap(tmp_path: Path) -> None:
    async def run() -> None:
        req = request()
        ctx = replace(req.context, deadline=req.context.deadline + 4)
        directory = tmp_path / "inc"
        directory.mkdir(mode=0o700)
        tmp_path.chmod(0o700)
        factory = ServiceFactory(ctx, directory, tmp_path)
        with (
            patch("taklebox.providers.worker_service._check_storage"),
            patch("taklebox.providers.worker_managed.clear", side_effect=AssertionError),
        ):
            with pytest.raises(OwnerError):
                await factory(req)
        assert factory.blocked
        with pytest.raises(OwnerError):
            await factory(req)

    asyncio.run(run())


@pytest.mark.parametrize("lost", ["eof", "silence", "forged"])
def test_independent_stop_without_executor_progress(tmp_path: Path, lost: str) -> None:
    tmp_path.chmod(0o700)
    spec = spec_for(tmp_path, request())
    with pair() as (executor, control):
        stream, peer = socket.socketpair()
        with stream, peer:
            lease = IncidentLease(tmp_path, OWNER)
            driver = Simulated(stream)
            if lost == "eof":
                executor.close()
            elif lost == "forged":
                send(executor, PONG + bytes(24))
            start = time.monotonic()
            try:
                if lost == "forged":
                    with pytest.raises(OwnerError):
                        supervise(spec, control, lease, cast(ProcessWorker, driver))
                else:
                    supervise(spec, control, lease, cast(ProcessWorker, driver))
            finally:
                lease.close()
            assert time.monotonic() - start < 5
            assert not driver.released and driver.aborts == 1
            assert peer.recv(1) == b""


@pytest.mark.parametrize("failure", ["missing", "extra", "wrong", "expired"])
def test_no_false_clean_receipt(tmp_path: Path, failure: str) -> None:
    from taklebox.providers.worker_service import CLEAN, METRICS

    async def run() -> None:
        spec = spec_for(tmp_path, request())
        with pair() as (a, b):
            owner = ServiceOwner(spec, a, Mock(wait=AsyncMock(return_value=0)))
            owner.stop()
            stamp = owner.cutoff if failure != "expired" else 1
            binding = bytes.fromhex(OWNER) if failure != "wrong" else bytes(32)
            msg = CLEAN + binding + stamp.to_bytes(8) + METRICS.pack(*([0] * 7))
            if failure != "missing":
                send(b, msg)
            if failure == "extra":
                send(b, msg)
            b.shutdown(socket.SHUT_WR)
            assert await owner.completion() == CleanupState.BLOCKED
            assert not owner.observed_cleanup

    asyncio.run(run())


def test_cancellation_while_factory_awaits_readiness(tmp_path: Path) -> None:
    async def run() -> None:
        directory = tmp_path / "inc"
        directory.mkdir(mode=0o700)
        tmp_path.chmod(0o700)
        req = request()
        factory = ServiceFactory(
            replace(req.context, deadline=req.context.deadline + 5), directory, tmp_path
        )
        holder: list[socket.socket] = []

        async def launch(*argv: str, stdin: int, **kwargs: object) -> asyncio.subprocess.Process:
            assert "taklebox.providers.worker_service" in argv
            holder.append(socket.socket(fileno=os.dup(stdin)))
            return cast(asyncio.subprocess.Process, Mock(wait=AsyncMock(return_value=1)))

        with (
            patch("taklebox.providers.worker_service._check_storage"),
            patch("taklebox.providers.worker_managed.clear", return_value=True),
            patch("asyncio.create_subprocess_exec", launch),
        ):
            task = asyncio.create_task(factory(req))
            async with asyncio.timeout(2):
                while not holder:
                    await asyncio.sleep(0.001)
                with holder[0] as peer:
                    peer.setblocking(False)
                    task.cancel()
                    assert (await asyncio.get_running_loop().sock_recv(peer, 32)).startswith(
                        b"TB1S"
                    )
                with pytest.raises(asyncio.CancelledError):
                    await task
            assert (
                factory.blocked and factory.active and factory.active.state == CleanupState.BLOCKED
            )
            with pytest.raises(OwnerError):
                await factory(req)

    asyncio.run(run())


@pytest.mark.parametrize("fault", ["none", "populated", "pipe", "exit", "counter"])
def test_real_driver_requires_all_evidence(fault: str) -> None:
    import subprocess

    from taklebox.providers.worker_cgroup import Counters, ExclusiveScope

    scope = Mock(spec=ExclusiveScope, profile=Profile.SMOKE)
    initial = Counters(0, 0, 0, 0, 0, 0, 0)
    scope.counters.side_effect = [
        initial,
        initial,
        replace(initial, cpu_usec=-1 if fault == "counter" else 1234),
    ]
    scope.empty.return_value = fault != "populated"
    child = Mock()
    child.reap_if_exited.return_value = True
    read, write = os.pipe()
    process = Mock(spec=subprocess.Popen, returncode=int(fault == "exit"))
    with (
        os.fdopen(read, "rb") as output,
        patch("taklebox.providers.worker_runtime.workload", return_value=()),
        patch("taklebox.providers.worker_runtime.subprocess.Popen", return_value=process),
        patch("taklebox.providers.worker_runtime.OwnedChild", return_value=child),
    ):
        process.stdout = output
        worker = ProcessWorker(OWNER, Case.TURN, scope, 1, 1, "a" * 64)
        # A fixture peer retained by a real launch would hold the endpoint.
        worker.released = time.monotonic_ns()
        os.write(write, time.monotonic_ns().to_bytes(8))
        assert worker.startup()
        if fault == "pipe":
            os.write(write, b"X")
        os.close(write)
        worker.request_abort()
        if fault == "none":
            assert worker.observe().complete(OWNER)
            scope.remove.assert_called_once()
        elif fault == "populated":
            assert not worker.observe().complete(OWNER)
        else:
            with pytest.raises(ContainmentError):
                worker.observe()
        if fault != "none":
            scope.remove.assert_not_called()
        worker.close()


@pytest.mark.parametrize("fault", ["late", "failed", "overdue"])
def test_cancel_during_subprocess_creation(tmp_path: Path, fault: str) -> None:
    async def run() -> None:
        directory = tmp_path / "inc"
        directory.mkdir(mode=0o700)
        tmp_path.chmod(0o700)
        req = request()
        factory = ServiceFactory(
            replace(req.context, deadline=req.context.deadline + 5), directory, tmp_path
        )
        started, resume, disconnected = asyncio.Event(), asyncio.Event(), asyncio.Event()
        launcher = Mock(wait=AsyncMock(return_value=1))
        collection = AsyncMock()

        async def launch(*argv: str, stdin: int, **kwargs: object) -> asyncio.subprocess.Process:
            started.set()
            with socket.socket(fileno=os.dup(stdin)) as peer:
                peer.setblocking(False)
                assert await asyncio.get_running_loop().sock_recv(peer, 32) == b""
                disconnected.set()
                await resume.wait()
                assert os.fstat(stdin) == os.fstat(peer.fileno())
            if fault == "failed":
                raise OSError
            return cast(asyncio.subprocess.Process, launcher)

        with (
            patch("taklebox.providers.worker_service._check_storage"),
            patch("taklebox.providers.worker_managed.clear", return_value=True),
            patch("taklebox.providers.worker_managed.collected", collection),
            patch("asyncio.create_subprocess_exec", launch),
        ):
            async with asyncio.timeout(2):
                task = asyncio.create_task(factory(req))
                await started.wait()
                with patch(
                    "taklebox.providers.worker_managed.MAX_CLEANUP_NS",
                    50_000_000 if fault == "overdue" else 5_000_000_000,
                ):
                    task.cancel()
                    await disconnected.wait()
                    task.cancel()
                    await asyncio.sleep(0)
                    assert not task.done() and factory.busy and factory.blocked
                    if fault != "overdue":
                        resume.set()
                    with pytest.raises(asyncio.CancelledError):
                        await task
                assert factory.launch and factory.blocked and not factory.active
                if fault == "overdue":
                    assert not factory.launch.done()
                    resume.set()
                    assert await factory.launch is launcher
                if fault == "late":
                    launcher.wait.assert_awaited_once()
                if fault == "overdue":
                    collection.assert_not_awaited()
                else:
                    collection.assert_awaited_once()
                with pytest.raises(OwnerError):
                    await factory(req)

    asyncio.run(run())


@pytest.mark.parametrize("race", ["cancel", "success", "failure", "caller", "disposal"])
def test_close_joins_partial_handoff(race: str) -> None:
    async def run() -> None:
        req = request()
        entered, interrupted, resume = asyncio.Event(), asyncio.Event(), asyncio.Event()
        stopping, release = asyncio.Event(), asyncio.Event()
        owner = Mock(state=CleanupState.ACTIVE, stop=Mock(side_effect=stopping.set))
        channel = Mock(exchange=AsyncMock())

        async def completion() -> CleanupState:
            await release.wait()
            owner.state = CleanupState.BLOCKED if race == "disposal" else CleanupState.CLEAN
            return cast(CleanupState, owner.state)

        owner.completion = completion

        async def factory(r: InferenceRequest) -> ManagedLease:
            entered.set()
            try:
                await asyncio.Future[None]()
                raise AssertionError
            except asyncio.CancelledError:
                interrupted.set()
                await resume.wait()
                if race == "failure":
                    raise OwnerError() from None
                if race in ("caller", "cancel"):
                    raise
                return ManagedLease(OWNER, 4096, channel, owner)

        provider = WorkerSessionProvider(req.context, factory, Mock())
        async with asyncio.timeout(2):
            await provider.__aenter__()
            account = asyncio.create_task(provider.account_input(req))
            await entered.wait()
            if race == "caller":
                account.cancel()
                await interrupted.wait()
            close = asyncio.create_task(provider.close())
            exit_task = asyncio.create_task(provider.__aexit__(None, None, None))
            await interrupted.wait()
            await asyncio.sleep(0)
            assert not close.done() and not exit_task.done()
            close.cancel()
            await asyncio.sleep(0)
            assert not close.done()
            resume.set()
            if race in ("success", "disposal"):
                await stopping.wait()
                assert not close.done() and not exit_task.done()
                release.set()
            with pytest.raises(asyncio.CancelledError):
                await close
            if race == "success":
                await exit_task
                assert not provider.blocked
            else:
                with pytest.raises(SessionError):
                    await exit_task
                assert provider.blocked
            with pytest.raises(
                {"failure": OwnerError, "caller": asyncio.CancelledError}.get(race, SessionError)
            ):
                await account
            channel.exchange.assert_not_awaited()
            assert owner.stop.call_count == int(race in ("success", "disposal"))

    asyncio.run(run())


def test_cancel_at_completed_factory_handoff() -> None:
    async def run() -> None:
        req = request()
        pending = asyncio.get_running_loop().create_future()
        owner = Mock(
            state=CleanupState.CLEAN, completion=AsyncMock(return_value=CleanupState.CLEAN)
        )
        provider = WorkerSessionProvider(req.context, lambda r: pending, Mock())
        await provider.__aenter__()
        task = asyncio.create_task(provider.account_input(req))
        await asyncio.sleep(0)
        pending.set_result(ManagedLease(OWNER, 4096, Mock(), owner))
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        owner.stop.assert_called_once()
        owner.completion.assert_awaited_once()
        assert provider.blocked
        with pytest.raises(SessionError):
            await provider.close()

    asyncio.run(run())


@pytest.mark.parametrize("limit", ["work", "session", "boot", "cleanup"])
def test_watchdog_send_cutoff_is_absolute(tmp_path: Path, limit: str) -> None:
    from taklebox.providers.worker_service import RENEW_NS, WATCHDOG_NS, refresh

    spec = replace(spec_for(tmp_path, request()), profile=Profile.LONG)
    end = spec.session - 1_000_000_000
    disposal = end if limit == "cleanup" else 0
    if limit == "boot":
        spec = replace(spec, boot=end)
    elif limit == "work":
        spec = replace(spec, work=end - 5_000_000_000)
    elif limit == "session":
        end = spec.session

    with (
        patch("taklebox.providers.worker_service.notify") as notify,
        patch("taklebox.providers.worker_service.time.monotonic_ns") as now,
        patch("taklebox.providers.worker_service.boot_ns") as boot,
    ):
        edge = end - WATCHDOG_NS - RENEW_NS
        now.return_value = boot.return_value = edge - 1
        assert refresh(spec, 0, disposal) == edge - 1
        assert refresh(spec, edge - 1, disposal) == edge - 1
        assert refresh(replace(spec, profile=Profile.SMOKE), 0) == 0
        for point in (edge, end - 1, end, end + WATCHDOG_NS):
            now.return_value = boot.return_value = point
            assert refresh(spec, 0, disposal) == 0
        notify.assert_called_once()


def test_terminal_stall_during_disposal_before_ceiling(tmp_path: Path) -> None:
    from taklebox.providers.worker_service import STALLING

    spec = replace(spec_for(tmp_path, request()), profile=Profile.LONG, case=Case.LATE_STALL)
    watch = Mock()
    watch.poll.return_value = CleanupState.TERMINATE
    watch.supervisor.cleanup_deadline_ns = spec.session

    def stopped(*args: object, **kwargs: object) -> Mock:
        revoke = args[4]
        assert callable(revoke)
        revoke()
        return watch

    instant = spec.session - 2_200_000_000
    with (
        pair() as (a, b),
        patch("taklebox.providers.worker_service.OwnerWatchdog", side_effect=stopped),
        patch("taklebox.providers.worker_service.notify") as notify,
        patch("taklebox.providers.worker_service.time.monotonic_ns", return_value=instant),
        patch("taklebox.providers.worker_service.time.sleep") as stall,
    ):
        with pytest.raises(OwnerError):
            supervise(spec, a, Mock(), Mock())
        notify.assert_not_called()
        stall.assert_called_once_with(10)
        assert b.recv(64) == STALLING + bytes.fromhex(spec.owner) + instant.to_bytes(8)


@pytest.mark.parametrize("bad", ["early", "future", "binding", "duplicate", "none"])
def test_near_ceiling_stall_never_releases_result(tmp_path: Path, bad: str) -> None:
    from taklebox.providers.worker_service import CLEAN, METRICS, STALLING

    async def run() -> None:
        now = time.monotonic_ns()
        spec = replace(
            spec_for(tmp_path, request()),
            profile=Profile.LONG,
            case=Case.LATE_STALL,
            work=now - 3_000_000_000,
            session=now + 2_000_000_000,
        )
        with pair() as (a, b):
            owner = ServiceOwner(spec, a, Mock(wait=AsyncMock(return_value=0)))
            owner.channel = Mock()
            stamp = {"early": now - 500_000_000, "future": now + 10**9}.get(bad, now)
            binding = bytes(32) if bad == "binding" else bytes.fromhex(spec.owner)
            data = STALLING + binding + stamp.to_bytes(8)
            if bad in ("duplicate", "none"):
                assert not owner._receive(data, None)
                assert owner.stall_ns == stamp
            if bad != "none":
                with pytest.raises(OwnerError):
                    owner._receive(data, None)
            else:
                owner.stop()
                receipt = CLEAN + binding + spec.session.to_bytes(8) + METRICS.pack(*([0] * 7))
                assert owner._receive(receipt, None)
                assert not owner.acknowledged
            b.close()
            assert await owner.completion() == CleanupState.BLOCKED

    asyncio.run(run())
