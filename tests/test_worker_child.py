"""Real direct-child evidence and independent polling of synthetic cleanup."""

import asyncio
import os
import signal
import subprocess
import sys
import time
from unittest.mock import patch

import pytest

from taklebox.providers.worker_child import (
    ChildEvidenceError,
    OwnedChild,
    require_owner_runtime,
)
from taklebox.providers.worker_supervision import CleanupEvidence, CleanupState, CleanupSupervisor
from taklebox.providers.worker_watchdog import watch_cleanup


def spawn_fixture() -> subprocess.Popen[bytes]:
    # Fixed credential-free child, no shell, descendants, files or network.
    return subprocess.Popen(
        [sys.executable, "-I", "-S", "-c", "import sys; sys.stdin.buffer.read(1)"],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        env={},
    )


def reap_bounded(child: OwnedChild) -> None:
    deadline = time.monotonic() + 3
    while not child.reap_if_exited():
        if time.monotonic() >= deadline:
            pytest.fail("owned child did not exit")
        time.sleep(0.01)


def finish_fixture(process: subprocess.Popen[bytes], child: OwnedChild | None) -> None:
    # Emergency test teardown only; Popen is the test's direct child.
    try:
        if child is not None:
            if not child.reaped:
                child.kill()
                reap_bounded(child)
            child.close()
        else:
            process.kill()
            process.wait(timeout=3)
    finally:
        if process.stdin is not None:
            process.stdin.close()


@pytest.mark.parametrize("force", [False, True])
def test_pidfd_signals_only_owned_child_and_reaps(force: bool) -> None:
    process = spawn_fixture()
    child: OwnedChild | None = None
    sibling: subprocess.Popen[bytes] | None = None
    try:
        sibling = spawn_fixture()
        child = OwnedChild(process)
        assert not child.reap_if_exited()
        with pytest.raises(ChildEvidenceError):
            child.close()
        if force:
            child.kill()
        else:
            child.terminate()
        reap_bounded(child)
        assert process.returncode == -(signal.SIGKILL if force else signal.SIGTERM)
        assert child.reaped
        with pytest.raises(ChildProcessError):
            os.waitpid(process.pid, os.WNOHANG)
        assert sibling.poll() is None
        child.close()
        child.close()
        child.kill()
        assert child.reap_if_exited()
    finally:
        try:
            finish_fixture(process, child)
        finally:
            if sibling is not None:
                finish_fixture(sibling, None)


def test_refuse_already_reaped_process() -> None:
    process = spawn_fixture()
    try:
        process.kill()
        process.wait(timeout=3)
        with pytest.raises(ChildEvidenceError):
            OwnedChild(process)
    finally:
        finish_fixture(process, None)


class LeaderOnlyDriver:
    """Actual direct-child observation with deliberately incomplete evidence."""

    def __init__(self, child: OwnedChild) -> None:
        self.child = child

    def request_abort(self) -> None:
        self.child.terminate()

    def terminate(self) -> None:
        self.child.terminate()

    def kill(self) -> None:
        self.child.kill()

    def observe(self) -> CleanupEvidence:
        return CleanupEvidence("owner", self.child.reap_if_exited(), False, False, False, False)


class Clock:
    now = 100

    def __call__(self) -> int:
        return self.now


def test_real_reaped_leader_is_not_containment_evidence() -> None:
    process = spawn_fixture()
    child: OwnedChild | None = None
    try:
        child = OwnedChild(process)
        driver = LeaderOnlyDriver(child)
        clock = Clock()
        supervisor = CleanupSupervisor(
            "owner",
            100,
            10_000_000_000,
            driver,
            lambda: None,
            lambda: None,
            clock=clock,
        )
        assert supervisor.stop() == CleanupState.ABORT
        reap_bounded(child)
        assert supervisor.poll() == CleanupState.ABORT
        clock.now = 5_000_000_100
        assert supervisor.poll() == CleanupState.BLOCKED
    finally:
        finish_fixture(process, child)


class Driver:
    def __init__(self) -> None:
        self.events: list[str] = []
        self.complete = False

    def request_abort(self) -> None:
        self.events.append("abort")

    def terminate(self) -> None:
        self.events.append("terminate")

    def kill(self) -> None:
        self.events.append("kill")

    def observe(self) -> CleanupEvidence:
        return CleanupEvidence(
            "owner", self.complete, self.complete, self.complete, self.complete, self.complete
        )


def test_watchdog_expires_without_worker_response() -> None:
    async def run() -> None:
        clock = Clock()
        driver = Driver()
        supervisor = CleanupSupervisor(
            "owner",
            101,
            10_000_000_000,
            driver,
            lambda: driver.events.append("close_results"),
            lambda: driver.events.append("close_transport"),
            clock=clock,
        )
        task = asyncio.create_task(watch_cleanup(supervisor))
        try:
            await asyncio.sleep(0)
            clock.now = 101
            while "abort" not in driver.events:
                await asyncio.sleep(0.001)
            assert driver.events == ["close_results", "close_transport", "abort"]
            clock.now = 5_000_000_101
            assert await task == CleanupState.BLOCKED
        finally:
            if not task.done():
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task

    async def bounded() -> None:
        async with asyncio.timeout(3):
            await run()

    asyncio.run(bounded())


def test_cancelled_watcher_starts_disposal_without_renewal() -> None:
    async def run() -> None:
        clock = Clock()
        driver = Driver()
        supervisor = CleanupSupervisor(
            "owner", 200, 10_000_000_000, driver, lambda: None, lambda: None, clock=clock
        )
        task = asyncio.create_task(watch_cleanup(supervisor))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert supervisor.state == CleanupState.ABORT
        assert driver.events == ["abort"]
        clock.now = 5_000_000_100
        assert await watch_cleanup(supervisor) == CleanupState.BLOCKED

    asyncio.run(run())


def test_normal_exit_is_observed_and_reaped_without_signaling() -> None:
    process = spawn_fixture()
    child: OwnedChild | None = None
    try:
        child = OwnedChild(process)
        assert process.stdin is not None
        process.stdin.close()
        reap_bounded(child)
        assert process.returncode == 0
        child.close()
    finally:
        finish_fixture(process, child)


@pytest.mark.parametrize(
    "name",
    [
        "pidfd_open",
        "waitid",
        "P_PIDFD",
        "WEXITED",
        "WNOHANG",
        "WNOWAIT",
        "CLD_EXITED",
        "CLD_KILLED",
        "CLD_DUMPED",
    ],
)
def test_owner_runtime_rejects_missing_os_capability(name: str) -> None:
    with patch.object(os, name, None), pytest.raises(ChildEvidenceError):
        require_owner_runtime()


def test_owner_runtime_rejects_missing_signal_capability() -> None:
    with patch.object(signal, "pidfd_send_signal", None), pytest.raises(ChildEvidenceError):
        require_owner_runtime()


def test_owner_runtime_self_pidfd_only() -> None:
    with (
        patch.object(os, "pidfd_open", return_value=42) as open_fd,
        patch.object(os, "close") as close_fd,
        patch.object(signal, "pidfd_send_signal") as send,
    ):
        require_owner_runtime()
    open_fd.assert_called_once_with(os.getpid())
    close_fd.assert_called_once_with(42)
    send.assert_not_called()


def test_owner_runtime_rejects_kernel_denial() -> None:
    with patch.object(os, "pidfd_open", side_effect=OSError()), pytest.raises(ChildEvidenceError):
        require_owner_runtime()
