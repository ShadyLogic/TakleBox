"""Owned, gated, model-free workload. Never accept argv, mounts or code from the wire."""

import os
import select
import signal
import socket
import subprocess
import time
from pathlib import Path

from taklebox.providers.worker_cgroup import ContainmentError, ExclusiveScope, Profile
from taklebox.providers.worker_child import OwnedChild
from taklebox.providers.worker_payload import Case
from taklebox.providers.worker_probe import _CHECKS, _NAMESPACES, _abort_unreleased, sandbox_prefix
from taklebox.providers.worker_supervision import CleanupEvidence

# A single byte read cannot steal any subsequent frame. Only the owner can
# write until after it has checked the ready record and transferred the peer.
_GATE = """
import errno,os,sys
fd=int(sys.argv[-1])
if fd:
    try: os.fstat(fd)
    except OSError as err:
        if err.errno!=errno.EBADF: sys.exit(2)
    else: sys.exit(2)
if os.read(0,1)!=b'R': sys.exit(2)
os.execve(sys.argv[1],sys.argv[1:],{})
"""
_ENTRY = (
    _CHECKS
    + """
sys.path.insert(0,"/worker")
from taklebox.providers.worker_payload import run
run()
"""
)
_MODULES = (
    "core/contracts",
    "providers/worker_wire",
    "providers/worker_admission",
    "providers/worker_identity",
    "providers/worker_boundary",
    "providers/worker_payload",
)


def workload(
    owner: str,
    case: Case,
    deadline: int,
    binding: str,
    profile: Profile,
    port: int = 0,
    canary: int = 0,
) -> tuple[str, ...]:
    root = Path(__file__).resolve().parents[1]
    mounts: list[str] = []
    for module in _MODULES:
        path = root / (module + ".py")
        if path.resolve(strict=True) != path or not path.is_file():
            raise ContainmentError()
        mounts.extend(("--ro-bind", str(path), "/worker/taklebox/" + module + ".py"))
    namespaces = tuple(os.readlink("/proc/self/ns/" + name) for name in (*_NAMESPACES, "time"))
    cpus = sorted(os.sched_getaffinity(0))
    if profile == Profile.FULL and len(cpus) != 4:
        raise ContainmentError()
    return (
        "/usr/bin/python3",
        "-I",
        "-S",
        "-B",
        "-c",
        _GATE,
        *sandbox_prefix(),
        *mounts,
        "--remount-ro",
        "/",
        "--chdir",
        "/",
        "--",
        "/usr/bin/python3",
        "-I",
        "-S",
        "-B",
        "-c",
        _ENTRY,
        *namespaces,
        owner,
        case.value,
        str(deadline),
        binding,
        str(profile.worker.tasks),
        ",".join(map(str, cpus)),
        str(port),
        str(canary),
    )


def _listener() -> socket.socket:
    # Dedicated synthetic host loopback listener. Prove reachability before
    # probing from the new network namespace. Never accept application data.
    listener = socket.socket()
    try:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(0.1)
        with socket.socket() as client:
            client.settimeout(0.1)
            client.connect(listener.getsockname())
            with listener.accept()[0] as check:
                if check.getpeername() != client.getsockname():
                    raise ContainmentError()
        return listener
    except BaseException:
        listener.close()
        raise


class ProcessWorker:
    """The owner alone has the pidfd, controller handles and abort duplicate."""

    def __init__(
        self, owner: str, case: Case, scope: ExclusiveScope, deadline: int, boot: int, binding: str
    ):
        self.owner = owner
        self.case = case
        self.scope = scope
        self.start = scope.counters()
        self.sample = 0
        self.abort_ns = 0
        self.metrics: tuple[int, ...] = ()
        self.term = False
        self.killed = False
        self.verified = False
        self.ready = False
        self.released = 0
        self.listener: socket.socket | None = None
        self.stream, peer = socket.socketpair()
        try:
            with peer:
                port = canary = 0
                if case == Case.ISOLATION:
                    self.listener = _listener()
                    port = self.listener.getsockname()[1]
                    canary = self.listener.fileno()
                    # A real inheritable descriptor must be closed at spawn.
                    self.listener.set_inheritable(True)
                self.process = subprocess.Popen(
                    workload(owner, case, deadline, binding, scope.profile, port, canary),
                    stdin=peer.fileno(),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    env={},
                )
            child = None
            try:
                child = OwnedChild(self.process)
                self.child = child
                if self.process.stdout is None:
                    raise ContainmentError()
                self.pipe = self.process.stdout
                os.set_blocking(self.pipe.fileno(), False)
                self.stream.setblocking(False)
                scope.attach(child)
            except BaseException:
                self.stream.close()
                _abort_unreleased(
                    self.process, child, min(deadline, time.monotonic_ns() + 10**9), boot
                )
                raise
        except BaseException:
            if self.listener is not None:
                self.listener.close()
            self.stream.close()
            raise

    def release(self) -> None:
        if self.released:
            raise ContainmentError()
        self.released = time.monotonic_ns()
        if self.stream.send(b"R") != 1:
            raise ContainmentError()

    def startup(self) -> bool:
        if not self.released:
            raise ContainmentError()
        try:
            data = os.read(self.pipe.fileno(), 9)
        except BlockingIOError:
            return False
        self.sample = int.from_bytes(data)
        if len(data) != 8 or not self.released <= self.sample <= time.monotonic_ns():
            raise ContainmentError()
        if self.listener is not None:
            if select.select([self.listener], [], [], 0)[0]:
                raise ContainmentError()
            self.listener.close()
        now = self.scope.counters()
        if self.case == Case.CPU:
            full = self.scope.profile == Profile.FULL
            elapsed = (time.monotonic_ns() - self.released) // 1000
            cpu = now.cpu_usec - self.start.cpu_usec
            # Allow a scheduler period on either side of the sampling window.
            if not full and now.throttled <= self.start.throttled:
                raise ContainmentError()
            if (
                not (1_760_000 if full else 440_000)
                <= cpu
                <= (elapsed + 200000) * (4 if full else 0.5)
            ):
                raise ContainmentError()
        if self.case == Case.MEMORY and self.stream.send(b"M") != 1:
            raise ContainmentError()
        if self.case == Case.TASKS and now.pids_denied <= self.start.pids_denied:
            raise ContainmentError()
        if self.case == Case.LEADER and (now.tasks < 3 or self.stream.send(b"L") != 1):
            raise ContainmentError()
        if self.case in (Case.TREE, Case.LATE_STALL):
            if now.tasks < 3:
                raise ContainmentError()
            # A stopped, pinned leader keeps the TERM stage from racing
            # descendant teardown. Only the pinned leaf kill can finish.
            self.child.stop_fixture()
        self.loaded_memory = now.memory
        self.ready = True
        return True

    def request_abort(self) -> None:
        self.abort_ns = time.monotonic_ns()
        try:
            self.stream.shutdown(socket.SHUT_RDWR)
        finally:
            self.stream.close()

    def terminate(self) -> None:
        self.child.terminate()
        self.term = True

    def kill(self) -> None:
        self.scope.kill()
        self.killed = True

    def observe(self) -> CleanupEvidence:
        reaped = self.child.reap_if_exited()
        empty = self.scope.empty()
        if not reaped or not empty:
            return CleanupEvidence(self.owner, reaped, empty, False, False, False)
        # No other endpoint was passed into the private namespaces. Require
        # EOF on the separate pipe even after recursive membership reaches 0.
        if self.case == Case.CLOCK:
            sample = os.read(self.pipe.fileno(), 8)
            if (
                len(sample) != 8
                or not self.abort_ns <= int.from_bytes(sample) <= time.monotonic_ns()
            ):
                raise ContainmentError()
        if os.read(self.pipe.fileno(), 1) != b"" or self.stream.fileno() != -1:
            raise ContainmentError()
        self.pipe.close()
        self.child.close()
        end = self.scope.counters()
        rc = self.process.returncode
        self.verified = self.ready and rc == 0 and not self.term and not self.killed
        if self.case == Case.MEMORY:
            self.verified = (
                self.ready
                and end.oom_kills > self.start.oom_kills
                and end.peak >= self.scope.profile.worker.memory * 9 // 10
                and rc != 0
            )
        elif self.case == Case.TERM:
            self.verified = self.ready and self.term and rc != 0
        elif self.case in (Case.TREE, Case.LATE_STALL):
            self.verified = self.ready and self.term and self.killed and rc == -signal.SIGKILL
        if not self.verified:
            # Unexpected exit / incomplete startup is not an authorized
            # incident resolution, even after observing recursive emptiness.
            raise ContainmentError()
        self.metrics = (
            end.cpu_usec - self.start.cpu_usec,
            end.throttled - self.start.throttled,
            self.loaded_memory,
            end.peak,
            end.oom_kills - self.start.oom_kills,
            end.pids_denied - self.start.pids_denied,
            time.monotonic_ns() - self.abort_ns,
        )
        if any(x < 0 for x in self.metrics):
            raise ContainmentError()
        self.scope.remove()
        # Empty dedicated PID/net namespaces have no surviving listener or
        # work. Worker success is a separate predicate from cleanup.
        return CleanupEvidence(self.owner, True, True, True, True, True)

    def close(self) -> None:
        if self.listener is not None:
            self.listener.close()
        self.stream.close()
        self.pipe.close()
