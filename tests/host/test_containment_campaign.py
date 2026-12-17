"""Explicit rootless qualification only. Never select this campaign in ordinary CI."""

import asyncio
import os
import secrets
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, Mock, call, patch

import pytest

from taklebox.core.contracts import (
    FinishReason,
    InferenceRequest,
    InferenceResult,
    JsonMapping,
    Message,
    OperationContext,
    Role,
)
from taklebox.providers.worker_cgroup import Profile
from taklebox.providers.worker_identity import serialize_request
from taklebox.providers.worker_managed import (
    ServiceFactory,
    clear,
    collected,
    manager_env,
    unit_command,
)
from taklebox.providers.worker_owner import OwnerError
from taklebox.providers.worker_payload import Case
from taklebox.providers.worker_service import boot_ns
from taklebox.providers.worker_session import ManagedLease, SessionError, WorkerSessionProvider
from taklebox.providers.worker_supervision import CleanupState
from taklebox.providers.worker_transport import PrivateChannel
from taklebox.providers.worker_wire import canonical_body

OPT_IN = "TAKLEBOX_HOST_QUALIFY"


def storage() -> tuple[Path, Path]:
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise RuntimeError("isolated interpreter required")
    directory = Path(os.environ["TAKLEBOX_INCIDENT_DIRECTORY"])
    temp = Path(os.environ["TMPDIR"])
    dev, ino = map(int, os.environ["TAKLEBOX_INCIDENT_ID"].split(":"))
    assert os.getuid() == os.geteuid() != 0
    assert directory.is_absolute() and directory.resolve(strict=True) == directory
    assert dev != os.stat("/").st_dev and dev == temp.stat().st_dev
    assert temp.resolve(strict=True) == temp and not temp.is_relative_to(directory)
    assert temp.stat().st_uid == os.getuid() and temp.stat().st_mode & 0o7777 == 0o700
    assert clear(directory, dev, ino)
    return directory, temp


def probe(preflight: bool) -> None:
    directory, temp = storage()
    owner = secrets.token_hex(32)
    mode = "--preflight-only" if preflight else "--confirm-synthetic"
    cmd = (
        *unit_command(owner, Profile.SMOKE, temp),
        "taklebox.providers.worker_probe",
        mode,
        "--owner",
        owner,
        "--incident-directory",
        str(directory),
    )
    start = boot_ns()
    result = subprocess.run(
        cmd, env=manager_env(), stdin=subprocess.DEVNULL, capture_output=True, timeout=13
    )
    elapsed = boot_ns() - start
    expected = (
        b"PASS: read-only containment preflight; worker NOT RUN\n"
        if preflight
        else b"PASS: fixed containment smoke only; native qualification NOT RUN\n"
    )
    # Do not echo raw unit diagnostics, arguments or stderr.
    for count in range(21):
        dev, ino = map(int, os.environ["TAKLEBOX_INCIDENT_ID"].split(":"))
        if clear(directory, dev, ino):
            break
        if count == 20:
            raise RuntimeError("scope collection unverified")
        time.sleep(0.05)
    if result.returncode or result.stdout != expected or result.stderr or not 0 < elapsed < 10**10:
        raise RuntimeError("C1 refused")


def setup(
    case: Case, profile: Profile, seconds: int = 10
) -> tuple[ServiceFactory, InferenceRequest]:
    directory, temp = storage()
    now = asyncio.get_running_loop().time()
    ctx = OperationContext("qualification", "session", now + seconds)
    request = InferenceRequest(
        OperationContext("qualification", "turn", now + seconds - 5),
        (Message(Role.USER, "synthetic"),),
        token_budget=2,
    )
    return ServiceFactory(ctx, directory, temp, profile=profile, case=case), request


@contextmanager
def sibling() -> Iterator[None]:
    # Fixed sibling of the launcher, outside the proof unit. Challenge
    # the same process on both sides of actual pressure and teardown.
    local, peer = socket.socketpair()
    code = "import os\nfor _ in range(2): os.write(1,os.read(0,16))"
    with (
        local,
        peer,
        subprocess.Popen(
            (sys.executable, "-I", "-S", "-B", "-c", code),
            stdin=peer.fileno(),
            stdout=peer.fileno(),
            stderr=subprocess.DEVNULL,
            env={},
            close_fds=True,
        ) as proc,
    ):
        peer.close()
        local.settimeout(1)

        def challenge() -> None:
            assert proc.poll() is None
            data = secrets.token_bytes(16)
            local.sendall(data)
            assert local.recv(16) == data

        try:
            challenge()
            yield
            challenge()
            assert proc.wait(timeout=1) == 0
        finally:
            local.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=1)


class ClockChannel:
    """Only the clock fixture has these fixed out-of-frame challenge slots."""

    def __init__(self, channel: PrivateChannel):
        self.channel = channel
        self.widths: list[int] = []
        self.offset = boot_ns() - time.monotonic_ns()

    async def samples(self) -> None:
        loop = asyncio.get_running_loop()
        for _ in range(3):
            nonce = secrets.token_bytes(16)
            lower = time.monotonic_ns()
            assert abs(int(loop.time() * 1e9) - lower) <= 1_000_000
            boot = boot_ns()
            await loop.sock_sendall(self.channel._socket, nonce)
            data = await self.channel._read_exact(40)
            upper = time.monotonic_ns()
            stamp = int.from_bytes(data[16:24])
            other_boot = int.from_bytes(data[24:32])
            assert data[:16] == nonce and lower <= stamp <= upper
            assert boot <= other_boot <= boot_ns()
            assert abs(other_boot - stamp - self.offset) <= 1_000_000
            assert int.from_bytes(data[32:]) == os.stat("/proc/self/ns/time").st_ino
            assert upper - lower <= 100_000_000
            self.widths.append(upper - lower)

    async def exchange(self, message: JsonMapping, deadline: float) -> JsonMapping:
        async with asyncio.timeout_at(deadline):
            if not self.widths:
                await self.samples()
            result = await self.channel.exchange(message, deadline)
            if message["kind"] == "consume":
                await asyncio.sleep(max(0, deadline - asyncio.get_running_loop().time() - 0.75))
                assert 0 < deadline - asyncio.get_running_loop().time() <= 0.75
            await self.samples()
            return result

    def close(self) -> None:
        self.channel.close()


async def turn(case: Case, profile: Profile) -> None:
    factory, request = setup(case, profile, 30 if profile == Profile.FULL else 10)

    def parse(req: InferenceRequest, tokens: tuple[int, ...]) -> InferenceResult:
        assert factory.active and factory.active.state == CleanupState.CLEAN and tokens == (42,)
        return InferenceResult(req.context, FinishReason.STOP, "fixed")

    clocks: list[ClockChannel] = []

    async def acquire(req: InferenceRequest) -> ManagedLease:
        lease = await factory(req)
        if case != Case.CLOCK:
            return lease
        assert isinstance(lease.channel, PrivateChannel)
        clock = ClockChannel(lease.channel)
        clocks.append(clock)
        return replace(lease, channel=clock)

    async with WorkerSessionProvider(factory.context, acquire, parse) as provider:
        measured = await provider.account_input(request)
        assert measured.input_tokens == len(canonical_body(serialize_request(request)))
        assert (await provider.generate(request)).text == "fixed"
        assert factory.active and factory.active.observed_cleanup
        if case == Case.CLOCK:
            assert len(clocks) == 1 and len(clocks[0].widths) == 9
            print("clock_brackets_ns", clocks[0].widths)
        print(case.value, factory.active.metrics)
    storage()


async def disposal(
    case: Case, profile: Profile, seconds: int = 10, *, expire: bool = False
) -> None:
    factory, request = setup(case, profile, seconds)
    lease = await factory(request)
    owner = factory.active
    assert owner
    start = time.monotonic()
    if case not in (Case.MEMORY, Case.LEADER) and not expire:
        lease.owner.stop()
    state = await lease.owner.completion()
    elapsed = time.monotonic() - start
    assert owner.observed_cleanup
    print(case.value, owner.metrics)
    if expire:
        assert request.context.deadline <= time.monotonic() < factory.context.deadline
        assert state == CleanupState.BLOCKED
    elif case in (Case.MEMORY, Case.LEADER):
        assert state == CleanupState.BLOCKED
    else:
        assert state == CleanupState.CLEAN and elapsed < 5
        if case == Case.TREE:
            assert elapsed >= 3
        if case == Case.TERM:
            assert elapsed >= 1
    storage()


async def cancellation(profile: Profile, *, startup: bool) -> None:
    factory, request = setup(Case.TURN, profile)
    reached = asyncio.Event()

    class Delayed:
        def __init__(self, lease: ManagedLease):
            self.lease = lease

        async def exchange(self, message: JsonMapping, deadline: float) -> JsonMapping:
            response = await self.lease.channel.exchange(message, deadline)
            if message["kind"] == "consume":
                # A real admitted result is in flight, still before acceptance.
                assert response["kind"] == "result"
                reached.set()
                await asyncio.Future[None]()
            return response

        def close(self) -> None:
            self.lease.channel.close()

    async def handoff(req: InferenceRequest) -> ManagedLease:
        lease = await factory(req)
        if startup:
            # Cancel with a service running but before provider ownership.
            reached.set()
            try:
                await asyncio.Future[None]()
            except asyncio.CancelledError:
                lease.owner.stop()
                await lease.owner.completion()
                raise
        return replace(lease, channel=Delayed(lease))

    parser = Mock()
    provider = WorkerSessionProvider(factory.context, handoff, parser)

    async def execute() -> None:
        async with provider:
            await provider.account_input(request)
            await provider.generate(request)

    task = asyncio.create_task(execute())
    try:
        async with asyncio.timeout_at(request.context.deadline):
            await reached.wait()
        start = time.monotonic()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert time.monotonic() - start < 5
        assert factory.active and factory.active.observed_cleanup
        assert factory.active.state == CleanupState.CLEAN
        assert provider.blocked == startup
        with pytest.raises(SessionError):
            await provider.capabilities(request.context)
        parser.assert_not_called()
        storage()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def loss(mode: str) -> None:
    factory, request = setup(
        Case.TURN, Profile.FULL if os.environ[OPT_IN] == "full" else Profile.SMOKE
    )
    await factory(request)
    owner = factory.active
    assert owner
    start = time.monotonic()
    if mode == "death":
        # The test's disposable synthetic executor only. Never target another PID.
        os.write(1, b"ready\n")
        os.kill(os.getpid(), signal.SIGKILL)
    elif mode == "stall":
        time.sleep(0.8)
    elif mode == "eof":
        owner.control.close()
    elif mode == "partial":
        # Abandon a partial worker frame with the executor lifetime channel gone.
        assert owner.channel
        owner.channel._socket.send(b"\x00")
        owner.control.close()
    else:
        raise AssertionError
    assert await owner.completion() == CleanupState.BLOCKED
    assert await asyncio.wait_for(owner.launcher.wait(), 4) == 0
    await collected(owner.spec)
    storage()
    assert time.monotonic() - start < 5


def executor_death() -> None:
    directory, _ = storage()
    dev, ino = map(int, os.environ["TAKLEBOX_INCIDENT_ID"].split(":"))
    # The child has the only executor endpoints. Do not inherit a control fd.
    env = {
        k: os.environ[k]
        for k in (OPT_IN, "TAKLEBOX_INCIDENT_DIRECTORY", "TAKLEBOX_INCIDENT_ID", "TMPDIR")
    }
    result = subprocess.run(
        (sys.executable, "-I", "-B", __file__, "--fixed-executor-death"),
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=10,
    )
    if result.returncode != -signal.SIGKILL or result.stdout != b"ready\n":
        raise RuntimeError("executor fault unverified")
    stop = time.monotonic() + 5
    while not clear(directory, dev, ino):
        if time.monotonic() >= stop:
            raise RuntimeError("executor loss cleanup unverified")
        time.sleep(0.02)
    assert time.monotonic() < stop


async def terminal(case: Case) -> None:
    factory, request = setup(case, Profile.LONG, 10 if case == Case.LATE_STALL else 20)
    # A crash can race delivery of the ready packet. Require positive
    # observation of that packet, an abnormal service exit and the exact latch.
    try:
        await factory(request)
    except OwnerError:
        pass
    owner = factory.active
    assert owner and owner.channel is not None
    absolute = owner.spec.session / 1e9
    bound = absolute if case == Case.LATE_STALL else min(absolute, owner.started / 1e9 + 5)
    async with asyncio.timeout_at(bound):
        assert await owner.completion() == CleanupState.BLOCKED
        assert await owner.launcher.wait() != 0
        await collected(owner.spec, incident=True)
    end = time.monotonic_ns()
    assert end < owner.spec.session and boot_ns() < owner.spec.boot
    if case == Case.LATE_STALL:
        assert owner.spec.work < owner.stall_ns < end
        print("stall_to_collection_ns", end - owner.stall_ns)
    print("session_margin_ns", owner.spec.session - end)
    marker = owner.spec.path / "unresolved-worker"
    if marker.read_bytes() != (owner.spec.owner + "\n").encode():
        raise RuntimeError("incident identity mismatch")
    assert not owner.observed_cleanup


def repetitions(key: str, length: int) -> tuple[int, ...]:
    values = os.environ["TAKLEBOX_" + key].split(",")
    assert len(values) == length and all(v.isascii() and v.isdecimal() for v in values)
    counts = tuple(map(int, values))
    assert min(counts) >= 1
    return counts


def campaign() -> None:
    mode = os.environ[OPT_IN]
    assert mode in {"small", "full", "ceiling", "owner-stall", "owner-late-stall", "owner-death"}
    storage()
    if mode.startswith("owner-"):
        # A trial always leaves ownership unresolved. Require a fresh manual
        # decision for each invocation, even within a multi-trial schedule.
        trial, total = repetitions("TERMINAL_TRIAL", 2)
        assert trial <= total
        asyncio.run(terminal(Case(mode)))
        print(f"C7 {mode} trial={trial}/{total} expected failure. HOLD for manual reconciliation.")
        return
    if mode == "ceiling":
        (trials,) = repetitions("CEILING_TRIALS", 1)
        for index in range(trials):
            started = boot_ns()
            asyncio.run(disposal(Case.TURN, Profile.FULL, 900, expire=True))
            print(f"C7 ceiling trial={index + 1} elapsed_ns={boot_ns() - started} PASS")
        return
    profile = Profile.FULL if mode == "full" else Profile.SMOKE
    key = "FULL_C2_C7_REPETITIONS" if mode == "full" else "C2_C7_REPETITIONS"
    counts = repetitions(key, 6)
    if mode == "small":
        probe(True)
        probe(False)
        print("C1 PASS")
    for number, count in enumerate(counts, 2):
        for index in range(count):
            started = boot_ns()
            if number == 2:
                with sibling():
                    for case in (Case.CPU, Case.TASKS):
                        asyncio.run(turn(case, profile))
                    asyncio.run(disposal(Case.MEMORY, profile, 30 if mode == "full" else 10))
            elif number in (3, 4):
                asyncio.run(turn(Case.CLOCK if number == 4 else Case.ISOLATION, profile))
            elif number == 5:
                for case in (Case.TURN, Case.TERM, Case.TREE, Case.LEADER):
                    with sibling():
                        asyncio.run(disposal(case, profile))
                for startup in (True, False):
                    with sibling():
                        asyncio.run(cancellation(profile, startup=startup))
            elif number == 6:
                for variant in ("stall", "eof", "partial"):
                    asyncio.run(loss(variant))
                executor_death()
            else:
                asyncio.run(disposal(Case.TURN, profile, expire=True))
            print(f"C{number} iteration={index + 1} elapsed_ns={boot_ns() - started} PASS")


@pytest.mark.parametrize(
    "mode", ["small", "full", "ceiling", "owner-late-stall", "owner-death", "owner-stall"]
)
def test_schedule_offline(mode: str) -> None:
    module = sys.modules[__name__]
    env = {
        OPT_IN: mode,
        "TAKLEBOX_C2_C7_REPETITIONS": "1,2,3,4,5,6",
        "TAKLEBOX_FULL_C2_C7_REPETITIONS": "6,5,4,3,2,1",
        "TAKLEBOX_CEILING_TRIALS": "2",
        "TAKLEBOX_TERMINAL_TRIAL": "2,3",
    }
    with (
        patch.dict(os.environ, env, clear=True),
        patch.object(module, "storage"),
        patch.object(module, "sibling", side_effect=nullcontext) as guard,
        patch.object(module, "probe") as smoke,
        patch.object(module, "turn", new_callable=AsyncMock) as run,
        patch.object(module, "disposal", new_callable=AsyncMock) as stop,
        patch.object(module, "cancellation", new_callable=AsyncMock) as cancel,
        patch.object(module, "loss", new_callable=AsyncMock) as lost,
        patch.object(module, "executor_death") as death,
        patch.object(module, "terminal", new_callable=AsyncMock) as fault,
    ):
        campaign()
        if mode.startswith("owner-"):
            fault.assert_awaited_once_with(Case(mode))
            smoke.assert_not_called()
            stop.assert_not_awaited()
            return
        fault.assert_not_awaited()
        if mode == "ceiling":
            assert stop.await_args_list == [call(Case.TURN, Profile.FULL, 900, expire=True)] * 2
            smoke.assert_not_called()
            return
        small = mode == "small"
        profile = Profile.SMOKE if small else Profile.FULL
        assert smoke.call_args_list == ([call(True), call(False)] if small else [])
        assert run.await_args_list.count(call(Case.CPU, profile)) == (1 if small else 6)
        assert run.await_args_list.count(call(Case.ISOLATION, profile)) == (2 if small else 5)
        assert run.await_args_list.count(call(Case.CLOCK, profile)) == (3 if small else 4)
        assert stop.await_args_list.count(call(Case.TREE, profile)) == (4 if small else 3)
        assert cancel.await_count == (8 if small else 6)
        assert guard.call_count == (25 if small else 24)
        assert death.call_count == (5 if small else 2)
        assert lost.await_count == 3 * death.call_count
        assert stop.await_args_list.count(call(Case.TURN, profile, expire=True)) == (
            6 if small else 1
        )
        assert all(len(entry.args) < 3 or entry.args[2] != 900 for entry in stop.await_args_list)


@pytest.mark.parametrize("bad", ["nonce", "stamp", "boot", "namespace", "none"])
def test_bracket_rejection_offline(bad: str) -> None:
    async def run() -> None:
        channel = Mock(spec=PrivateChannel)
        channel._socket = Mock()
        loop = asyncio.get_running_loop()
        with patch.object(loop, "sock_sendall", new_callable=AsyncMock) as send:

            async def reply(count: int) -> bytes:
                assert send.await_args is not None
                nonce = bytes(send.await_args.args[1])
                ns = os.stat("/proc/self/ns/time").st_ino
                return (
                    (bytes([nonce[0] ^ 1]) + nonce[1:] if bad == "nonce" else nonce)
                    + (0 if bad == "stamp" else time.monotonic_ns()).to_bytes(8)
                    + (0 if bad == "boot" else boot_ns()).to_bytes(8)
                    + (0 if bad == "namespace" else ns).to_bytes(8)
                )

            channel._read_exact = reply
            clock = ClockChannel(channel)
            if bad == "none":
                await clock.samples()
                assert len(clock.widths) == 3
            else:
                with pytest.raises(AssertionError):
                    await clock.samples()
                assert not clock.widths

    asyncio.run(run())


@pytest.mark.skipif(OPT_IN not in os.environ, reason="requires explicit host authorization")
def test_qualified_host_campaign() -> None:
    try:
        campaign()
    except Exception:
        pytest.fail("Host evidence incomplete. HOLD and inspect privately.", pytrace=False)


if __name__ == "__main__" and sys.argv[1:] == ["--fixed-executor-death"]:
    if os.environ.get(OPT_IN) not in {"small", "full"}:
        raise SystemExit(1)
    asyncio.run(loss("death"))
