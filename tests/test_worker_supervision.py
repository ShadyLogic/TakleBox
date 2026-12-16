"""Private transport and independently polled cleanup policy fixtures."""

import asyncio
import socket
from dataclasses import replace

import pytest

from taklebox.core.contracts import JsonMapping
from taklebox.providers.worker_supervision import (
    ABORT_GRACE_NS,
    MAX_CLEANUP_NS,
    TERM_GRACE_NS,
    CleanupEvidence,
    CleanupState,
    CleanupSupervisor,
)
from taklebox.providers.worker_transport import PrivateChannel
from taklebox.providers.worker_wire import FrameError, decode_frame, encode_frame

CANCEL: JsonMapping = {"kind": "cancel", "version": 1}
CANCELLED: JsonMapping = {"kind": "cancelled", "version": 1}


async def peer_read(peer: socket.socket, count: int) -> bytes:
    loop = asyncio.get_running_loop()
    data = bytearray()
    while len(data) < count:
        chunk = await loop.sock_recv(peer, count - len(data))
        assert chunk
        data.extend(chunk)
    return bytes(data)


def test_private_pair_round_trip() -> None:
    async def run() -> None:
        channel, peer = PrivateChannel.pair()
        loop = asyncio.get_running_loop()

        async def respond() -> None:
            header = await peer_read(peer, 4)
            payload = await peer_read(peer, int.from_bytes(header, "big"))
            assert decode_frame(header + payload) == CANCEL
            for byte in encode_frame(CANCELLED):
                await loop.sock_sendall(peer, bytes([byte]))

        try:
            async with asyncio.TaskGroup() as group:
                group.create_task(respond())
                assert await channel.exchange(CANCEL, loop.time() + 2) == CANCELLED
        finally:
            channel.close()
            peer.close()

    asyncio.run(run())


@pytest.mark.parametrize("failure", ["eof", "oversize", "wrong_direction", "timeout"])
def test_transport_failure_is_terminal(failure: str) -> None:
    async def run() -> None:
        channel, peer = PrivateChannel.pair()
        loop = asyncio.get_running_loop()
        try:
            if failure == "eof":
                peer.shutdown(socket.SHUT_WR)
            elif failure == "oversize":
                await loop.sock_sendall(peer, (262145).to_bytes(4, "big"))
            elif failure == "wrong_direction":
                await loop.sock_sendall(peer, encode_frame(CANCEL))
            deadline = loop.time() + (0.02 if failure == "timeout" else 2)
            with pytest.raises(FrameError):
                await channel.exchange(CANCEL, deadline)
            with pytest.raises(FrameError):
                await channel.exchange(CANCEL, loop.time() + 2)
        finally:
            channel.close()
            peer.close()

    asyncio.run(run())


def test_transport_task_cancel_closes_and_never_reuses() -> None:
    async def run() -> None:
        channel, peer = PrivateChannel.pair()
        loop = asyncio.get_running_loop()
        try:
            task = asyncio.create_task(channel.exchange(CANCEL, loop.time() + 2))
            await asyncio.wait_for(peer_read(peer, len(encode_frame(CANCEL))), timeout=2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert await loop.sock_recv(peer, 1) == b""
            with pytest.raises(FrameError):
                await channel.exchange(CANCEL, loop.time() + 2)
        finally:
            channel.close()
            peer.close()

    asyncio.run(run())


class Clock:
    now = 100

    def __call__(self) -> int:
        return self.now


class Driver:
    def __init__(self) -> None:
        self.events: list[str] = []
        self.evidence = CleanupEvidence("owner", False, False, False, False, False)
        self.fail_abort = False

    def request_abort(self) -> None:
        self.events.append("abort")
        if self.fail_abort:
            raise RuntimeError("synthetic failure")

    def terminate(self) -> None:
        self.events.append("terminate")

    def kill(self) -> None:
        self.events.append("kill")

    def observe(self) -> CleanupEvidence:
        self.events.append("observe")
        return self.evidence


def fixture(
    session_deadline: int = 100 + 2 * MAX_CLEANUP_NS,
) -> tuple[CleanupSupervisor, Driver, Clock]:
    clock = Clock()
    driver = Driver()
    supervisor = CleanupSupervisor(
        "owner",
        100,
        session_deadline,
        driver,
        lambda: driver.events.append("close_results"),
        lambda: driver.events.append("close_transport"),
        clock=clock,
    )
    return supervisor, driver, clock


def complete_evidence() -> CleanupEvidence:
    return CleanupEvidence("owner", True, True, True, True, True)


def test_expiry_closes_acceptance_before_abort_and_escalates() -> None:
    supervisor, driver, clock = fixture()
    assert supervisor.poll() == CleanupState.ABORT
    assert driver.events == ["close_results", "close_transport", "abort", "observe"]
    clock.now = 100 + ABORT_GRACE_NS
    assert supervisor.poll() == CleanupState.TERMINATE
    clock.now = 100 + TERM_GRACE_NS
    assert supervisor.poll() == CleanupState.KILL
    assert driver.events.count("terminate") == 1
    assert driver.events.count("kill") == 1
    assert supervisor.stop() == CleanupState.KILL
    driver.evidence = complete_evidence()
    assert supervisor.poll() == CleanupState.CLEAN
    assert supervisor.poll() == CleanupState.CLEAN


@pytest.mark.parametrize(
    "missing",
    [
        "leader_reaped",
        "descendants_empty",
        "descriptors_closed",
        "listeners_absent",
        "work_stopped",
    ],
)
def test_incomplete_cleanup_evidence_blocks_permanently(missing: str) -> None:
    supervisor, driver, clock = fixture()
    driver.evidence = CleanupEvidence(
        "owner",
        missing != "leader_reaped",
        missing != "descendants_empty",
        missing != "descriptors_closed",
        missing != "listeners_absent",
        missing != "work_stopped",
    )
    assert supervisor.stop() == CleanupState.ABORT
    clock.now = 100 + MAX_CLEANUP_NS
    assert supervisor.poll() == CleanupState.BLOCKED
    driver.evidence = complete_evidence()
    assert supervisor.poll() == CleanupState.BLOCKED
    assert supervisor.stop() == CleanupState.BLOCKED


def test_late_poll_does_not_renew_cleanup_deadline() -> None:
    supervisor, driver, clock = fixture()
    clock.now += MAX_CLEANUP_NS
    driver.evidence = complete_evidence()
    assert supervisor.poll() == CleanupState.BLOCKED
    assert driver.events == ["close_results", "close_transport"]


def test_short_session_caps_cleanup_and_escalates_early() -> None:
    supervisor, driver, clock = fixture(100 + ABORT_GRACE_NS)
    assert supervisor.stop() == CleanupState.KILL
    assert "kill" in driver.events
    clock.now += ABORT_GRACE_NS
    driver.evidence = complete_evidence()
    assert supervisor.poll() == CleanupState.BLOCKED


def test_wrong_owner_and_failed_abort_never_become_clean() -> None:
    supervisor, driver, _ = fixture()
    driver.evidence = replace(complete_evidence(), owner_id="other")
    assert supervisor.stop() == CleanupState.ABORT
    driver.evidence = complete_evidence()
    assert supervisor.poll() == CleanupState.BLOCKED

    supervisor, driver, clock = fixture()
    driver.fail_abort = True
    assert supervisor.stop() == CleanupState.ABORT
    clock.now += TERM_GRACE_NS
    assert supervisor.poll() == CleanupState.KILL
    driver.evidence = complete_evidence()
    assert supervisor.poll() == CleanupState.BLOCKED


def test_external_close_cancels_active_exchange_without_waiting_for_deadline() -> None:
    async def run() -> None:
        channel, peer = PrivateChannel.pair()
        loop = asyncio.get_running_loop()
        try:
            task = asyncio.create_task(channel.exchange(CANCEL, loop.time() + 60))
            await asyncio.wait_for(peer_read(peer, len(encode_frame(CANCEL))), timeout=2)
            channel.close()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, timeout=2)
            with pytest.raises(FrameError):
                await channel.exchange(CANCEL, loop.time() + 2)
        finally:
            channel.close()
            peer.close()

    asyncio.run(run())


def test_competing_exchange_is_refused_without_queueing() -> None:
    async def run() -> None:
        channel, peer = PrivateChannel.pair()
        loop = asyncio.get_running_loop()
        try:
            task = asyncio.create_task(channel.exchange(CANCEL, loop.time() + 60))
            await asyncio.wait_for(peer_read(peer, len(encode_frame(CANCEL))), timeout=2)
            with pytest.raises(FrameError):
                await channel.exchange(CANCEL, loop.time() + 2)
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, timeout=2)
            assert await loop.sock_recv(peer, 1) == b""
        finally:
            channel.close()
            peer.close()

    asyncio.run(run())
