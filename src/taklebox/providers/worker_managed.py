"""Internal, opt-in systemd acquisition for the one fixed synthetic implementation."""

import asyncio
import hashlib
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

from taklebox.core.contracts import InferenceRequest, OperationContext
from taklebox.providers.worker_cgroup import Profile
from taklebox.providers.worker_identity import deadline_ns, serialize_request
from taklebox.providers.worker_owner import MAX_SESSION_NS, OwnerError
from taklebox.providers.worker_payload import Case, identity
from taklebox.providers.worker_service import (
    CLEAN,
    METRICS,
    PING,
    PONG,
    READY,
    REJECT,
    RENEW_NS,
    STALLING,
    STOP,
    WATCHDOG_NS,
    Spec,
    boot_ns,
    send,
)
from taklebox.providers.worker_session import ManagedLease
from taklebox.providers.worker_supervision import MAX_CLEANUP_NS, CleanupState
from taklebox.providers.worker_transport import PrivateChannel
from taklebox.providers.worker_wire import VERSION, encode_frame

# Don't inherit the user manager environment into the owner or its bootstrap.
_EXEC = """
import os,sys
env={"LANG":"C.UTF-8","PATH":"/usr/bin:/bin","TMPDIR":sys.argv[1]}
if "NOTIFY_SOCKET" in os.environ: env["NOTIFY_SOCKET"]=os.environ["NOTIFY_SOCKET"]
os.execve(sys.argv[2],sys.argv[2:],env)
"""


def manager_env() -> dict[str, str]:
    return {
        "PATH": "/usr/bin:/bin",
        "LC_ALL": "C",
        "SYSTEMD_COLORS": "0",
        "XDG_RUNTIME_DIR": f"/run/user/{os.geteuid()}",
    }


def unit_command(owner: str, profile: Profile, temp: Path) -> tuple[str, ...]:
    props = [
        "Delegate=cpu memory pids",
        "DelegateSubgroup=owner",
        "KillMode=control-group",
        "Restart=no",
        "TimeoutStopSec=2s",
        "UMask=0077",
        "NoNewPrivileges=yes",
        "MemorySwapMax=0",
        "CPUQuota=500%" if profile == Profile.FULL else "CPUQuota=100%",
        f"MemoryMax={profile.outer.memory}",
        f"TasksMax={profile.outer.tasks}",
    ]
    if profile == Profile.SMOKE:
        props.extend(("RuntimeMaxSec=10s", "NotifyAccess=none"))
    else:
        props.extend(
            ("RuntimeMaxSec=900s", "NotifyAccess=main", "WatchdogSec=2s", "WatchdogSignal=SIGKILL")
        )
    if profile == Profile.FULL:
        cpus = sorted(os.sched_getaffinity(0))[:4]
        if len(cpus) != 4:
            raise OwnerError()
        props.append("CPUAffinity=" + " ".join(map(str, cpus)))
    return (
        "/usr/bin/systemd-run",
        "--user",
        "--wait",
        "--pipe",
        "--collect",
        "--quiet",
        "--no-ask-password",
        "--expand-environment=no",
        f"--unit=taklebox-proof-{owner}.service",
        "--service-type=exec",
        "--working-directory=/",
        *("--property=" + p for p in props),
        "--",
        "/usr/bin/python3",
        "-I",
        "-S",
        "-B",
        "-c",
        _EXEC,
        str(temp),
        sys.executable,
        "-I",
        "-B",
        "-m",
    )


def clear(directory: Path, device: int, inode: int, *, incident: bool = False) -> bool:
    """Trusted local observations only. A failed query is never absence."""
    info = directory.stat()
    if (
        directory.resolve(strict=True) != directory
        or (info.st_dev, info.st_ino) != (device, inode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o7777 != 0o700
    ):
        raise OwnerError()
    expected = {"unresolved-worker"} if incident else set()
    if set(os.listdir(directory)) != expected:
        return False
    result = subprocess.run(
        (
            "/usr/bin/systemctl",
            "--user",
            "--no-pager",
            "--no-legend",
            "--plain",
            "--full",
            "--all",
            "list-units",
            "taklebox-proof-*",
        ),
        env=manager_env(),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=1,
        check=True,
    )
    if result.stderr:
        raise OwnerError()
    if result.stdout.strip():
        return False

    def fail(exc: OSError) -> None:
        raise exc

    return not any(
        name.startswith("taklebox-proof-")
        for _, dirs, _ in os.walk("/sys/fs/cgroup", onerror=fail, followlinks=False)
        for name in dirs
    )


async def collected(spec: Spec, *, incident: bool = False) -> None:
    for _ in range(21):
        if await asyncio.to_thread(clear, spec.path, spec.device, spec.inode, incident=incident):
            return
        await asyncio.sleep(0.05)
    raise OwnerError()


def packet(ctrl: socket.socket) -> tuple[bytes, socket.socket | None]:
    # recvmsg with CLOEXEC: never leak a received endpoint into a concurrent exec.
    import array

    ids = array.array("i")
    data, ancillary, flags, _ = ctrl.recvmsg(
        128, socket.CMSG_SPACE(ids.itemsize), socket.MSG_CMSG_CLOEXEC
    )
    try:
        for level, kind, payload in ancillary:
            if level != socket.SOL_SOCKET or kind != socket.SCM_RIGHTS:
                raise OwnerError()
            ids.frombytes(payload)
        if flags & (socket.MSG_CTRUNC | socket.MSG_TRUNC) or len(ids) != int(
            data.startswith(READY)
        ):
            raise OwnerError()
        if not ids:
            return data, None
        endpoint = socket.socket(fileno=ids[0])
        ids.pop()
        return data, endpoint
    finally:
        for fd in ids:
            os.close(fd)


class ServiceOwner:
    """Executor-side monitor. Never signals, kills, reaps or resolves a worker."""

    def __init__(self, spec: Spec, control: socket.socket, launcher: asyncio.subprocess.Process):
        self.spec = spec
        self.control = control
        self.launcher = launcher
        self.started = time.monotonic_ns()
        self.ready = asyncio.Event()
        self.channel: PrivateChannel | None = None
        self.state = CleanupState.ACTIVE
        self.cutoff = spec.work + MAX_CLEANUP_NS
        self.stall_ns = 0
        self.requested = False
        self.acknowledged = False
        self.observed_cleanup = False
        self.metrics: tuple[int, ...] = ()
        self.task = asyncio.create_task(self._monitor())

    def stop(self) -> None:
        if self.state != CleanupState.ACTIVE:
            return
        self.state = CleanupState.ABORT
        now = time.monotonic_ns()
        self.cutoff = min(self.cutoff, now + MAX_CLEANUP_NS)
        try:
            send(self.control, STOP + now.to_bytes(8))
            self.requested = True
        except OSError:
            self.control.close()
        # The owner must receive STOP before EOF can race it. It shuts
        # down its data duplicate. The monitor closes our copy on exit.

    async def completion(self) -> CleanupState:
        return await asyncio.shield(self.task)

    def _receive(self, data: bytes, endpoint: socket.socket | None) -> bool:
        if endpoint is not None:
            try:
                if (
                    self.state != CleanupState.ACTIVE
                    or self.channel is not None
                    or len(data) != 44
                    or data[:36] != READY + bytes.fromhex(self.spec.owner)
                    or not self.started <= int.from_bytes(data[-8:]) <= time.monotonic_ns()
                ):
                    raise OwnerError()
                self.channel = PrivateChannel(endpoint)
                self.ready.set()
                return False
            except BaseException:
                endpoint.close()
                raise
        if data.startswith(STALLING):
            stamp = int.from_bytes(data[36:])
            if (
                self.spec.case != Case.LATE_STALL
                or self.channel is None
                or self.stall_ns
                or len(data) != 44
                or data[4:36] != bytes.fromhex(self.spec.owner)
                or not self.spec.work <= stamp <= time.monotonic_ns()
                or not 0 < self.spec.session - stamp <= WATCHDOG_NS + RENEW_NS
            ):
                raise OwnerError()
            self.stall_ns = stamp
            return False
        if len(data) == 20 and data.startswith(PING):
            if self.state == CleanupState.ACTIVE:
                send(self.control, PONG + data[4:] + time.monotonic_ns().to_bytes(8))
            return False
        if (
            len(data) != 44 + METRICS.size
            or data[:4] not in (CLEAN, REJECT)
            or data[4:36] != bytes.fromhex(self.spec.owner)
        ):
            raise OwnerError()
        deadline = int.from_bytes(data[36:44])
        self.metrics = METRICS.unpack(data[44:])
        if deadline > self.cutoff or time.monotonic_ns() >= deadline:
            raise OwnerError()
        self.cutoff = deadline
        self.acknowledged = self.requested and not self.stall_ns and data[:4] == CLEAN
        return True

    async def _monitor(self) -> CleanupState:
        complete = False
        try:
            while time.monotonic_ns() < self.cutoff and boot_ns() < self.spec.boot:
                try:
                    data, endpoint = packet(self.control)
                except BlockingIOError:
                    await asyncio.sleep(0.01)
                    continue
                if not data:
                    break
                if complete:
                    if endpoint is not None:
                        endpoint.close()
                    raise OwnerError()
                complete = self._receive(data, endpoint)
            else:
                raise OwnerError()
            async with asyncio.timeout_at(self.cutoff / 1e9):
                if await self.launcher.wait() != 0 or not complete:
                    raise OwnerError()
                await collected(self.spec)
            self.observed_cleanup = time.monotonic_ns() < self.cutoff and boot_ns() < self.spec.boot
            if (
                self.acknowledged
                and time.monotonic_ns() < self.cutoff
                and boot_ns() < self.spec.boot
            ):
                self.state = CleanupState.CLEAN
                return self.state
        except Exception:
            pass
        finally:
            self.control.close()
            if self.channel is not None:
                self.channel.close()
            if self.state != CleanupState.CLEAN:
                self.state = CleanupState.BLOCKED
            self.ready.set()
        return self.state


class ServiceFactory:
    """Trusted run-scoped activation. No ordinary provider registration."""

    def __init__(
        self,
        context: OperationContext,
        directory: Path,
        temp: Path,
        *,
        profile: Profile = Profile.SMOKE,
        case: Case = Case.TURN,
    ):
        self.context = context
        self.directory = directory
        self.temp = temp
        self.profile = profile
        self.case = case
        info = directory.stat()
        self.device = info.st_dev
        self.inode = info.st_ino
        remaining = deadline_ns(context.deadline) - time.monotonic_ns()
        if not MAX_CLEANUP_NS < remaining <= MAX_SESSION_NS:
            raise OwnerError()
        self.boot = boot_ns() + remaining
        self.active: ServiceOwner | None = None
        self.blocked = False
        self.busy = False
        self.launch: asyncio.Task[asyncio.subprocess.Process] | None = None

    async def _spawn(self, spec: Spec, peer: socket.socket) -> asyncio.subprocess.Process:
        # Keep stdin alive until the subprocess transport has taken ownership.
        with peer:
            if self.blocked:
                raise OwnerError()
            spec.check()
            return await asyncio.create_subprocess_exec(
                *unit_command(spec.owner, spec.profile, self.temp),
                "taklebox.providers.worker_service",
                *spec.args(),
                env=manager_env(),
                stdin=peer.fileno(),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )

    async def _observe_partial(self, spec: Spec, cutoff: int) -> None:
        # The executor endpoint is already closed. No heartbeat or gate
        # release is possible, even if systemd activation completes late.
        assert self.launch is not None
        try:
            async with asyncio.timeout_at(cutoff / 1e9):
                try:
                    launcher = await asyncio.shield(self.launch)
                    await launcher.wait()
                except Exception:
                    # Transport creation can fail after the manager received
                    # the request. Still observe the unit and original store.
                    pass
                await collected(spec)
        except Exception:
            # A partial handoff is always blocked, even on clean collection.
            pass

    def _spec(self, request: InferenceRequest) -> Spec:
        info = self.temp.stat()
        if (
            request.context.run_id != self.context.run_id
            or self.temp.resolve(strict=True) != self.temp
            or info.st_uid != os.geteuid()
            or info.st_dev != self.device
            or not self.temp.is_dir()
            or info.st_mode & 0o7777 != 0o700
            or self.temp.is_relative_to(self.directory)
        ):
            raise OwnerError()
        now = time.monotonic_ns()
        if abs(deadline_ns(asyncio.get_running_loop().time()) - now) > 1_000_000:
            raise OwnerError()
        session = deadline_ns(self.context.deadline)
        boot = self.boot
        if self.profile == Profile.SMOKE:
            session = min(session, now + 10**10)
            boot = min(boot, boot_ns() + 10**10)
        frame = encode_frame(
            {"version": VERSION, "kind": "prepare", "request": serialize_request(request)}
        )
        spec = Spec(
            secrets.token_hex(32),
            self.directory,
            self.device,
            self.inode,
            deadline_ns(request.context.deadline),
            session,
            boot,
            hashlib.sha256(frame[4:]).hexdigest(),
            self.profile,
            self.case,
        )
        spec.check()
        return spec

    async def __call__(self, request: InferenceRequest) -> ManagedLease:
        if self.busy or self.blocked or (self.active and self.active.state != CleanupState.CLEAN):
            self.blocked = True
            if self.active:
                self.active.stop()
            raise OwnerError()
        self.busy = True
        self.launch = None
        self.active = None
        try:
            spec = self._spec(request)
            async with asyncio.timeout_at(request.context.deadline):
                if not await asyncio.to_thread(clear, spec.path, spec.device, spec.inode):
                    raise OwnerError()
                if self.blocked:
                    raise OwnerError()
                spec.check()
                local, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
                try:
                    local.setblocking(False)
                    self.launch = asyncio.create_task(self._spawn(spec, peer))
                    launcher = await asyncio.shield(self.launch)
                    owner = ServiceOwner(spec, local, launcher)
                    self.active = owner
                except BaseException:
                    self.blocked = True
                    local.close()
                    if self.launch is None:
                        peer.close()
                    else:
                        # Keep the late handle tracked even after the fixed
                        # observation budget. Never signal the unit from here.
                        self.launch.add_done_callback(
                            lambda task: None if task.cancelled() else task.exception()
                        )
                        now = time.monotonic_ns()
                        cutoff = min(
                            spec.work + MAX_CLEANUP_NS,
                            now + MAX_CLEANUP_NS,
                            now + spec.boot - boot_ns(),
                        )
                        observation = asyncio.create_task(self._observe_partial(spec, cutoff))
                        while not observation.done():
                            try:
                                await asyncio.shield(observation)
                            except asyncio.CancelledError:
                                continue
                    raise
                await owner.ready.wait()
                if owner.state != CleanupState.ACTIVE or owner.channel is None or self.blocked:
                    raise OwnerError()
                return ManagedLease(
                    identity(spec.owner, self.case).digest(), 4096, owner.channel, owner
                )
        except BaseException:
            self.blocked = True
            if self.active:
                self.active.stop()
                while not self.active.task.done():
                    try:
                        await self.active.completion()
                    except asyncio.CancelledError:
                        continue
            raise
        finally:
            self.busy = False
