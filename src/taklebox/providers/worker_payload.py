"""Fixed model-free payload. Only the gated sandbox entry calls run()."""

import errno
import hashlib
import os
import signal
import socket
import sys
import time
from enum import StrEnum
from typing import cast

from taklebox.core.contracts import InferenceRequest, JsonMapping
from taklebox.providers.worker_identity import (
    RunnerIdentity,
    deadline_ns,
    parse_request,
    semantic_worker,
    serialize_request,
)
from taklebox.providers.worker_wire import canonical_body, decode_frame, frame_body_size


class Case(StrEnum):
    TURN = "turn"
    CLOCK = "clock"
    ISOLATION = "isolation"
    CPU = "cpu"
    TASKS = "tasks"
    MEMORY = "memory"
    TERM = "term"
    TREE = "tree"
    LEADER = "leader"
    STALL = "owner-stall"
    LATE_STALL = "owner-late-stall"
    DEATH = "owner-death"


def identity(owner: str, case: Case) -> RunnerIdentity:
    # Synthetic protocol identity only. Never use for native artifact claims.
    tag = hashlib.sha256(b"synthetic/v1/" + case.encode()).hexdigest()
    return RunnerIdentity(owner, tag, tag, tag, tag, tag, tag, tag)


def _check(condition: bool) -> None:
    if not condition:
        raise RuntimeError("fixture refused")


def _isolation(port: int, canary: int) -> None:
    if port:
        _check(1024 <= port <= 65535 and canary > 2)
        try:
            os.fstat(canary)
        except OSError as exc:
            _check(exc.errno == errno.EBADF)
        else:
            raise RuntimeError
        with open("/proc/self/uid_map", encoding="ascii") as mapping:
            inside, outside, count = map(int, mapping.read().split())
            _check(inside == os.geteuid() and outside != 0 and count == 1)
        _check({int(x) for x in os.listdir("/proc") if x.isdecimal()} <= {1, 2})

    # No config path, host socket or writable input may be reachable.
    _check(os.getpid() in (1, 2))
    _check(not os.environ.keys() - {"LC_CTYPE"})
    for path in ("/", "/usr", "/worker", "/proc"):
        _check(bool(os.statvfs(path).f_flag & os.ST_RDONLY))
    for file in ("/deny", "/usr/deny", "/worker/deny", "/sys/fs/cgroup/cgroup.procs"):
        try:
            fd = os.open(file, os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600)
        except OSError as exc:
            _check(exc.errno in {errno.EROFS, errno.EACCES, errno.ENOENT})
        else:
            os.close(fd)
            raise RuntimeError
    _check(not os.path.exists("/run") and not os.path.exists("/sys/fs/cgroup"))
    _check(not os.path.exists("/proc/1/root/home"))
    _check(all(name == "lo" for _, name in socket.if_nameindex()))
    # No packets leave the namespace. No external address is contacted.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.1)
        _check(
            probe.connect_ex(("127.0.0.1", port or 1)) in {errno.ECONNREFUSED, errno.ENETUNREACH}
        )
    try:
        os.unshare(os.CLONE_NEWUSER)
    except OSError as error:
        _check(error.errno in {errno.EPERM, errno.ENOSPC})
    else:
        raise RuntimeError


def _pressure(case: Case, tasks: int) -> None:
    if case == Case.CPU:
        # Saturate each selected core on the final affinity profile.
        pids: list[int] = []
        if tasks == 64:
            for _ in range(3):
                child = os.fork()
                if not child:
                    start = time.process_time()
                    while time.process_time() - start < 0.45:
                        pass
                    os._exit(0)
                pids.append(child)
        start = time.process_time()
        while time.process_time() - start < 0.45:
            pass
        for pid in pids:
            _check(os.waitpid(pid, 0) == (pid, 0))
    if case == Case.TASKS:
        children: list[int] = []
        r, w = os.pipe()
        try:
            for _ in range(tasks + 1):
                try:
                    pid = os.fork()
                except BlockingIOError as exc:
                    _check(exc.errno == errno.EAGAIN and bool(children))
                    break
                if pid == 0:
                    os.close(w)
                    os.read(r, 1)
                    os._exit(0)
                children.append(pid)
            else:
                raise RuntimeError
        finally:
            os.close(w)
            os.close(r)
            for pid in children:
                _check(os.waitpid(pid, 0) == (pid, 0))


def _read(n: int) -> bytes:
    data = bytearray()
    while len(data) < n:
        chunk = os.read(0, n - len(data))
        if not chunk:
            # Disconnect invalidates even a partial frame. Never evaluate it.
            return b""
        data.extend(chunk)
    return bytes(data)


def _samples(channel: socket.socket) -> None:
    for _ in range(3):
        challenge = _read(16)
        _check(len(challenge) == 16)
        channel.sendall(
            challenge
            + time.monotonic_ns().to_bytes(8)
            + time.clock_gettime_ns(time.CLOCK_BOOTTIME).to_bytes(8)
            + os.stat("/proc/self/ns/time").st_ino.to_bytes(8)
        )


def run() -> None:
    owner, variant, deadline, expected, limit, cpus, port, canary = sys.argv[-8:]
    case = Case(variant)
    _check((case == Case.ISOLATION) == bool(int(port) and int(canary)))
    _isolation(int(port), int(canary))
    _check(sorted(os.sched_getaffinity(0)) == [int(v) for v in cpus.split(",")])
    tasks = int(limit)
    _check(tasks in (8, 64))
    _pressure(case, tasks)
    if case in (Case.TREE, Case.LATE_STALL, Case.LEADER):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        r, w = os.pipe()
        if os.fork() == 0:
            os.close(r)
            os.write(w, b"T")
            if case == Case.LEADER:
                time.sleep(0.4)
                os._exit(0)
            os.close(w)
            while True:
                signal.pause()
        os.close(w)
        _check(os.read(r, 1) == b"T")
        os.close(r)
    # The second endpoint (stdout) is only the bounded startup/EOF pipe.
    os.write(1, time.monotonic_ns().to_bytes(8))
    if case == Case.LEADER:
        # Exit the sandbox payload first, leaving an inherited startup pipe
        # with its descendant. PID namespace teardown must account for it.
        _check(_read(1) == b"L")
        return
    if case in (Case.TREE, Case.LATE_STALL, Case.TERM):
        while True:
            signal.pause()
    if case == Case.MEMORY:
        # Fixed ceiling. The parent verifies the actual local OOM event.
        _check(_read(1) == b"M")
        blocks = []
        for _ in range(65 if tasks == 8 else 8193):
            blocks.append(bytearray(1024**2))
        raise RuntimeError
    worker = None
    with socket.socket(fileno=os.dup(0)) as channel:
        if case == Case.CLOCK:
            _samples(channel)
        while header := _read(4):
            body = _read(frame_body_size(header))
            if not body:
                break
            if worker is None:
                frame = decode_frame(header + body)
                _check(frame["kind"] == "prepare")
                req = parse_request(cast(JsonMapping, frame["request"]))
                _check(deadline_ns(req.context.deadline) == int(deadline))
                _check(hashlib.sha256(body).hexdigest() == expected)
                worker = semantic_worker(
                    identity(owner, case),
                    req.context,
                    4096,
                    req.token_budget,
                    _render,
                    lambda tokens, reserve, abort: () if abort() else (42,),
                )
            channel.sendall(worker.handle(header + body))
            if case == Case.CLOCK:
                _samples(channel)
    if case == Case.CLOCK:
        os.write(1, time.monotonic_ns().to_bytes(8))


def _render(request: InferenceRequest) -> tuple[int, ...]:
    return tuple(canonical_body(serialize_request(request)))
