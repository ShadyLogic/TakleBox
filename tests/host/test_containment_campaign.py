"""Explicit rootless qualification only. Never select this campaign in ordinary CI."""

import asyncio
import os
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from taklebox.core.contracts import (
    FinishReason,
    InferenceRequest,
    InferenceResult,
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
from taklebox.providers.worker_session import WorkerSessionProvider
from taklebox.providers.worker_supervision import CleanupState
from taklebox.providers.worker_wire import canonical_body

OPT_IN = "TAKLEBOX_HOST_QUALIFY"
pytestmark = pytest.mark.skipif(
    OPT_IN not in os.environ, reason="requires explicit host authorization"
)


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


async def turn(case: Case, profile: Profile) -> None:
    factory, request = setup(case, profile, 30 if profile == Profile.FULL else 10)

    def parse(req: InferenceRequest, tokens: tuple[int, ...]) -> InferenceResult:
        assert factory.active and factory.active.state == CleanupState.CLEAN and tokens == (42,)
        return InferenceResult(req.context, FinishReason.STOP, "fixed")

    async with WorkerSessionProvider(factory.context, factory, parse) as provider:
        measured = await provider.account_input(request)
        assert measured.input_tokens == len(canonical_body(serialize_request(request)))
        assert (await provider.generate(request)).text == "fixed"
        assert factory.active and factory.active.observed_cleanup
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


async def loss(mode: str) -> None:
    factory, request = setup(Case.TURN, Profile.SMOKE)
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
    factory, request = setup(case, Profile.LONG, 20)
    # A crash can race delivery of the ready packet. Require positive
    # observation of that packet, an abnormal service exit and the exact latch.
    try:
        await factory(request)
    except OwnerError:
        pass
    owner = factory.active
    assert owner and owner.channel is not None
    async with asyncio.timeout_at(owner.started / 1e9 + 5):
        assert await owner.completion() == CleanupState.BLOCKED
        assert await owner.launcher.wait() != 0
        await collected(owner.spec, incident=True)
    marker = owner.spec.path / "unresolved-worker"
    if marker.read_bytes() != (owner.spec.owner + "\n").encode():
        raise RuntimeError("incident identity mismatch")
    assert not owner.observed_cleanup


def campaign() -> None:
    mode = os.environ[OPT_IN]
    assert mode in {"small", "full", "owner-stall", "owner-death"}
    storage()
    if mode.startswith("owner-"):
        asyncio.run(terminal(Case(mode)))
        print("C7 expected owner failure observed. HOLD for manual reconciliation.")
        return
    profile = Profile.FULL if mode == "full" else Profile.SMOKE
    # No implicit one-run default. The approved manifest supplies the
    # repetition counts for the complete groups, independently of grouping.
    counts = tuple(map(int, os.environ["TAKLEBOX_C2_C7_REPETITIONS"].split(",")))
    assert len(counts) == 6 and all(n >= 1 for n in counts)
    if mode == "small":
        probe(True)
        probe(False)
        print("C1 PASS")
    for number, count in enumerate(counts, 2):
        for index in range(count):
            started = boot_ns()
            if number == 2:
                for case in (Case.CPU, Case.TASKS):
                    asyncio.run(turn(case, profile))
                asyncio.run(disposal(Case.MEMORY, profile, 30 if mode == "full" else 10))
            elif number in (3, 4):
                asyncio.run(turn(Case.CLOCK if number == 4 else Case.TURN, profile))
            elif number == 5:
                for case in (Case.TURN, Case.TERM, Case.TREE, Case.LEADER):
                    asyncio.run(disposal(case, profile))
            elif number == 6:
                for variant in ("stall", "eof", "partial"):
                    asyncio.run(loss(variant))
                executor_death()
            else:
                asyncio.run(disposal(Case.TURN, profile, expire=True))
                if mode == "full":
                    asyncio.run(disposal(Case.TURN, profile, 900, expire=True))
            print(f"C{number} iteration={index + 1} elapsed_ns={boot_ns() - started} PASS")


def test_qualified_host_campaign() -> None:
    try:
        campaign()
    except Exception:
        pytest.fail("Host evidence incomplete. HOLD and inspect privately.", pytrace=False)


if __name__ == "__main__" and sys.argv[1:] == ["--fixed-executor-death"]:
    if os.environ.get(OPT_IN) not in {"small", "full"}:
        raise SystemExit(1)
    asyncio.run(loss("death"))
