"""Fixed synthetic systemd service main. Single independent cleanup authority."""

import os
import secrets
import select
import socket
import struct
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from taklebox.providers.worker_cgroup import ExclusiveScope, Profile
from taklebox.providers.worker_child import require_owner_runtime
from taklebox.providers.worker_incident import IncidentLease, valid_owner
from taklebox.providers.worker_owner import (
    HEARTBEAT_NS,
    MAX_SESSION_NS,
    POLL_SECONDS,
    OwnerError,
    OwnerWatchdog,
)
from taklebox.providers.worker_payload import Case
from taklebox.providers.worker_probe import _check_storage
from taklebox.providers.worker_runtime import ProcessWorker
from taklebox.providers.worker_supervision import MAX_CLEANUP_NS, CleanupState

# Private sequenced packets. One random outstanding challenge and one
# unidirectional descriptor transfer. No data traffic on the lifetime socket.
METRICS = struct.Struct("!7Q")
VERSION = b"TB1"
PING = VERSION + b"?"
PONG = VERSION + b"!"
READY = VERSION + b"R"
STOP = VERSION + b"S"
CLEAN = VERSION + b"C"
REJECT = VERSION + b"X"
STALLING = VERSION + b"F"
WATCHDOG_NS = 2_000_000_000
RENEW_NS = 250_000_000


def boot_ns() -> int:
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


@dataclass(frozen=True)
class Spec:
    owner: str
    path: Path
    device: int
    inode: int
    work: int
    session: int
    boot: int
    binding: str
    profile: Profile
    case: Case

    def check(self) -> None:
        _check_storage(self.path)
        info = self.path.stat()
        now = time.monotonic_ns()
        remaining = self.session - now
        maximum = 10**10 if self.profile == Profile.SMOKE else MAX_SESSION_NS
        if not (
            valid_owner(self.owner)
            and valid_owner(self.binding)
            and (info.st_dev, info.st_ino) == (self.device, self.inode)
            and now < self.work <= self.session - MAX_CLEANUP_NS
            and remaining <= maximum
            and MAX_CLEANUP_NS < self.boot - boot_ns() <= maximum
            and type(self.case) is Case
            and type(self.profile) is Profile
            and (self.case not in (Case.STALL, Case.LATE_STALL) or self.profile != Profile.SMOKE)
        ):
            raise OwnerError()

    def args(self) -> tuple[str, ...]:
        return (
            self.owner,
            str(self.path),
            str(self.device),
            str(self.inode),
            str(self.work),
            str(self.session),
            str(self.boot),
            self.binding,
            self.profile.value,
            self.case.value,
        )


def send(sock: socket.socket, data: bytes) -> None:
    if sock.send(data) != len(data):
        raise OwnerError()


class Challenge:
    def __init__(self) -> None:
        self.pending = b""
        self.sent = 0

    def issue(self, sock: socket.socket, now: int) -> None:
        if not self.pending and now - self.sent >= 100_000_000:
            self.pending = secrets.token_bytes(16)
            self.sent = now
            send(sock, PING + self.pending)

    def accept(self, data: bytes, now: int) -> int:
        stamp = int.from_bytes(data[-8:])
        if (
            not self.pending
            or len(data) != 28
            or data[:-8] != PONG + self.pending
            or not self.sent <= stamp <= now
            or now - self.sent >= HEARTBEAT_NS
        ):
            raise OwnerError()
        self.pending = b""
        return stamp


def notify(address: str) -> None:
    if not address:
        raise OwnerError()
    target = "\0" + address[1:] if address.startswith("@") else address
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.setblocking(False)
        if sock.sendto(b"WATCHDOG=1", target) != 10:
            raise OwnerError()


def refresh(spec: Spec, last: int, disposal: int = 0) -> int:
    # Leave a full watchdog interval and one scheduling margin before the
    # earliest absolute bound. This limits when we *send*, not when the
    # manager processes notifications or establishes recursive emptiness.
    now = time.monotonic_ns()
    end = min(spec.session, spec.work + MAX_CLEANUP_NS, disposal or spec.session)
    if (
        spec.profile != Profile.SMOKE
        and now - last >= RENEW_NS
        and min(end - now, spec.boot - boot_ns()) > WATCHDOG_NS + RENEW_NS
    ):
        notify(os.environ.get("NOTIFY_SOCKET", ""))
        return now
    return last


def supervise(spec: Spec, ctrl: socket.socket, lease: IncidentLease, driver: ProcessWorker) -> None:
    accepting = True

    def revoke() -> None:
        nonlocal accepting
        accepting = False

    watch = OwnerWatchdog(
        lease, driver, spec.work, spec.session, revoke, lambda: None, boot_ceiling_ns=spec.boot
    )
    challenge = Challenge()
    requested = False
    fault = False
    last_notify = 0
    while True:
        state = watch.poll()
        if state == CleanupState.BLOCKED:
            raise OwnerError()
        if state == CleanupState.CLEAN:
            # Unexpected exits never supply a successful turn receipt.
            verdict = CLEAN if requested and driver.verified and not fault else REJECT
            try:
                send(
                    ctrl,
                    verdict
                    + bytes.fromhex(spec.owner)
                    + watch.supervisor.cleanup_deadline_ns.to_bytes(8)
                    + METRICS.pack(*driver.metrics),
                )
            except OSError:
                if requested:
                    raise
            if fault:
                raise OwnerError()
            return
        if not fault:
            try:
                last_notify = refresh(spec, last_notify, watch.supervisor.cleanup_deadline_ns)
            except Exception:
                fault = True
                watch.lost_executor()
                continue
        now = time.monotonic_ns()
        if not accepting:
            if (
                spec.case == Case.LATE_STALL
                and state == CleanupState.TERMINATE
                and 0 < spec.session - now <= WATCHDOG_NS + RENEW_NS
            ):
                # Once the work deadline triggered disposal, stall with a
                # stopped leader and live descendant before recursive kill.
                send(ctrl, STALLING + bytes.fromhex(spec.owner) + now.to_bytes(8))
                time.sleep(10)
                raise OwnerError()
            time.sleep(POLL_SECONDS)
            continue
        try:
            challenge.issue(ctrl, now)
            readable, _, _ = select.select([ctrl], [], [], POLL_SECONDS)
            if readable:
                data = ctrl.recv(64)
                if not data:
                    watch.lost_executor()
                    continue
                now = time.monotonic_ns()
                if watch.poll() != CleanupState.ACTIVE:
                    continue
                if data.startswith(STOP):
                    stamp = int.from_bytes(data[4:])
                    if len(data) != 12 or not 0 < stamp <= now:
                        raise OwnerError()
                    requested = True
                    watch.supervisor.stop(stamp)
                    continue
                watch.heartbeat(challenge.accept(data, now))
                if not driver.released:
                    # No untrusted work until an actual live executor answered.
                    if watch.poll() == CleanupState.ACTIVE:
                        driver.release()
            if not driver.released or watch.poll() != CleanupState.ACTIVE:
                continue
            if not driver.ready and driver.startup():
                if watch.poll() != CleanupState.ACTIVE:
                    continue
                # Ready binds the fresh incarnation and worker clock sample.
                ready = READY + bytes.fromhex(spec.owner) + driver.sample.to_bytes(8)
                if socket.send_fds(ctrl, [ready], [driver.stream.fileno()]) != len(ready):
                    raise OwnerError()
                if spec.case == Case.DEATH:
                    os._exit(90)
                if spec.case == Case.STALL:
                    # Authorized terminal fault case. Manager must kill the whole unit.
                    time.sleep(10)
                    raise OwnerError()
            if driver.child.reap_if_exited():
                watch.stop()
        except (BrokenPipeError, ConnectionResetError):
            watch.lost_executor()
        except Exception:
            fault = True
            watch.lost_executor()


def serve(spec: Spec, ctrl: socket.socket) -> None:
    if ctrl.family != socket.AF_UNIX or ctrl.type != socket.SOCK_SEQPACKET:
        raise OwnerError()
    ctrl.setblocking(False)
    require_owner_runtime()
    spec.check()
    refresh(spec, 0)
    scope = ExclusiveScope(spec.owner, spec.profile)
    try:
        spec.check()
        lease = IncidentLease(spec.path, spec.owner)
        try:
            scope.create()
            spec.check()
            driver = ProcessWorker(spec.owner, spec.case, scope, spec.work, spec.boot, spec.binding)
            try:
                supervise(spec, ctrl, lease, driver)
            finally:
                driver.close()
        finally:
            lease.close()
    finally:
        scope.close()


def main() -> int:
    try:
        owner, path, device, inode, work, session, boot, binding, profile, case = sys.argv[1:]
        spec = Spec(
            owner,
            Path(path),
            int(device),
            int(inode),
            int(work),
            int(session),
            int(boot),
            binding,
            Profile(profile),
            Case(case),
        )
        with socket.socket(fileno=os.dup(0)) as ctrl:
            serve(spec, ctrl)
        return 0
    except Exception:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
