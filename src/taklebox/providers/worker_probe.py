"""Explicit fixed, model-free containment smoke candidate; never a live provider."""

import argparse
import os
import stat
import subprocess
import time
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from taklebox.providers.worker_cgroup import ContainmentError, ExclusiveScope, ScopeCheck
from taklebox.providers.worker_child import (
    ChildCheck,
    ChildEvidenceError,
    OwnedChild,
    require_owner_runtime,
)
from taklebox.providers.worker_incident import IncidentLease
from taklebox.providers.worker_supervision import CleanupEvidence, CleanupState, CleanupSupervisor

_BOOTSTRAP = """
import os, sys
if sys.stdin.buffer.read(1) != b'R':
    sys.exit(2)
os.execve(sys.argv[1], sys.argv[1:], {})
"""
_NAMESPACES = ("user", "pid", "net", "ipc", "uts", "cgroup")
_CHECKS = """
import os, sys
names = ("user", "pid", "net", "ipc", "uts", "cgroup")
for name, expected in zip(names, sys.argv[1:7], strict=True):
    if os.readlink("/proc/self/ns/" + name) == expected:
        sys.exit(2)
if os.readlink("/proc/self/ns/time") != sys.argv[7]:
    sys.exit(2)
with open("/proc/self/status", encoding="ascii") as stream:
    status = dict(line.split(":", 1) for line in stream if ":" in line)
if os.geteuid() == 0 or int(status["CapEff"].strip(), 16) != 0:
    sys.exit(2)
if status["NoNewPrivs"].strip() != "1":
    sys.exit(2)
for path in ("/", "/usr", "/proc"):
    if not os.statvfs(path).f_flag & os.ST_RDONLY:
        sys.exit(2)
for path in ("/home", "/run/user", "/sys/fs/cgroup", "/dev"):
    if os.path.exists(path):
        sys.exit(2)
fds = [name for name in os.listdir("/proc/self/fd")
       if os.path.exists("/proc/self/fd/" + name)]
if set(fds) != {"0", "1", "2"}:
    sys.exit(2)
"""
_FIXTURE = (
    "import sys\nif len(sys.argv)!=8: sys.exit(2)\n" + _CHECKS + 'os.write(1, b"fixture-ok\\n")\n'
)
# Only the reviewed fixed fixture; never caller/model-supplied command or mount.


def sandbox_prefix() -> tuple[str, ...]:
    return (
        "/usr/bin/bwrap",
        "--unshare-user",
        "--disable-userns",
        "--unshare-pid",
        "--unshare-net",
        "--unshare-ipc",
        "--unshare-uts",
        "--unshare-cgroup",
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--proc",
        "/proc",
        "--remount-ro",
        "/proc",
    )


def fixture_argv() -> tuple[str, ...]:
    namespaces = tuple(os.readlink(f"/proc/self/ns/{name}") for name in (*_NAMESPACES, "time"))
    return (
        *sandbox_prefix(),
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
        _FIXTURE,
        *namespaces,
    )


class FixtureWorker:
    """Trusted fixed smoke driver. Never treat fixture output as native attestation."""

    def __init__(
        self, owner: str, scope: ExclusiveScope, process: subprocess.Popen[bytes], child: OwnedChild
    ) -> None:
        self._owner = owner
        self._scope = scope
        self._process = process
        self._child = child
        self._released = False
        self._evidence: CleanupEvidence | None = None

    def release(self, deadline_ns: int, boot_work_deadline: int) -> None:
        if self._released or self._process.stdin is None:
            raise ContainmentError()
        self._scope.attach(self._child)
        if (
            time.monotonic_ns() >= deadline_ns
            or time.clock_gettime_ns(time.CLOCK_BOOTTIME) >= boot_work_deadline
        ):
            raise ContainmentError()
        self._released = True
        if self._process.stdin.write(b"R") != 1:
            raise ContainmentError()
        self._process.stdin.flush()
        self.close_input()

    def close_input(self) -> None:
        if self._process.stdin is not None:
            self._process.stdin.close()

    def request_abort(self) -> None:
        self.close_input()

    def terminate(self) -> None:
        self._child.terminate()

    def kill(self) -> None:
        self._scope.kill()

    def leader_exited(self) -> bool:
        return self._child.reap_if_exited()

    def observe(self) -> CleanupEvidence:
        if self._evidence is not None:
            return self._evidence
        reaped = self._child.reap_if_exited()
        empty = self._scope.empty()
        if not reaped or not empty:
            return CleanupEvidence(self._owner, reaped, empty, False, False, False)
        stdout = self._process.stdout
        if stdout is None:
            raise ContainmentError()
        os.set_blocking(stdout.fileno(), False)
        try:
            raw = os.read(stdout.fileno(), 64)
            eof = os.read(stdout.fileno(), 1) == b""
        finally:
            stdout.close()
        self.close_input()
        self._child.close()
        self._scope.remove()
        # Only our fixed, reviewed fixture has this meaning. It has no socket
        # creation, descriptor transfer, model, tool or native evaluation code.
        # Require successful exit AND exact local assertions, not output alone.
        passed = self._released and self._process.returncode == 0 and raw == b"fixture-ok\n" and eof
        self._evidence = CleanupEvidence(self._owner, True, True, eof, passed, passed)
        return self._evidence

    def close_handles(self) -> None:
        self.close_input()
        if self._process.stdout is not None:
            self._process.stdout.close()


class ProbeStage(StrEnum):
    STORAGE = "storage"
    OWNER_RUNTIME = "owner-runtime"
    SCOPE = "scope"
    INCIDENT = "incident"
    CREATE = "create"
    NAMESPACE_REFERENCE = "namespace-reference"
    BOOTSTRAP_SPAWN = "bootstrap-spawn"
    PIDFD_OPEN = "pidfd-open"
    PIDFD_WAIT = "pidfd-wait"
    SUPERVISOR_INIT = "supervisor-init"
    ATTACH_RELEASE = "attach-release"
    SUPERVISION = "supervision"
    RESOLVE = "resolve"


@dataclass(slots=True)
class ProbeProgress:
    stage: ProbeStage = ProbeStage.STORAGE


def _check_storage(directory: Path) -> None:
    if (
        not directory.is_absolute()
        or directory.resolve(strict=True) != directory
        or directory.stat().st_dev == Path("/").stat().st_dev
        or os.geteuid() == 0
    ):
        raise ContainmentError()


def preflight(owner: str, directory: Path, progress: ProbeProgress) -> None:
    """Read-only owner-side checks; no lease, cgroup writes or worker launch."""
    progress.stage = ProbeStage.STORAGE
    _check_storage(directory)
    progress.stage = ProbeStage.OWNER_RUNTIME
    require_owner_runtime()
    progress.stage = ProbeStage.SCOPE
    scope = ExclusiveScope(owner)
    try:
        progress.stage = ProbeStage.INCIDENT
        info = directory.stat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o700
            or any(directory.iterdir())
        ):
            raise ContainmentError()
    finally:
        scope.close()


def _abort_unreleased(
    process: subprocess.Popen[bytes],
    child: OwnedChild | None,
    deadline_ns: int,
    boot_ceiling: int,
) -> None:
    """Best-effort bounded EOF/reap before release; never resolve the incident.

    Before OwnedChild exists, Popen retains exclusive direct-child wait
    authority. No PID-only signal or adoption. Once pinned, use only that
    owner. On any fault or timeout the dedicated manager is the fallback.
    """
    try:
        if process.stdin is not None:
            process.stdin.close()
        if process.stdout is not None:
            process.stdout.close()
        while (
            time.monotonic_ns() < deadline_ns
            and time.clock_gettime_ns(time.CLOCK_BOOTTIME) < boot_ceiling
        ):
            if child is None:
                if process.poll() is not None:
                    return
            elif child.reap_if_exited():
                child.close()
                return
            time.sleep(0.02)
    except Exception:
        # Do not hide the original failure or claim successful cleanup.
        return


def run_fixture(owner: str, directory: Path, *, progress: ProbeProgress | None = None) -> None:
    """One tiny standalone C1 smoke, only inside the exact dedicated user unit.

    Require a canonical directory on non-root storage; the operator must
    verify the exact intended mount and reuse the same incident directory.
    No external executor lifetime channel yet. The trusted service main owns
    the child independently; manager fallback and owner-death tests are later
    gates. On any ambiguity, leave marker and exit nonzero for unit cleanup.
    """
    progress = progress if progress is not None else ProbeProgress()
    progress.stage = ProbeStage.STORAGE
    _check_storage(directory)
    start = time.monotonic_ns()
    boot_ceiling = time.clock_gettime_ns(time.CLOCK_BOOTTIME) + 10_000_000_000
    work_deadline = start + 5_000_000_000
    session_deadline = start + 10_000_000_000
    progress.stage = ProbeStage.OWNER_RUNTIME
    require_owner_runtime()
    if (
        time.monotonic_ns() >= work_deadline
        or time.clock_gettime_ns(time.CLOCK_BOOTTIME) >= boot_ceiling - 5_000_000_000
    ):
        raise ContainmentError()
    progress.stage = ProbeStage.SCOPE
    scope = ExclusiveScope(owner)
    try:
        progress.stage = ProbeStage.INCIDENT
        lease = IncidentLease(directory, owner)
        try:
            progress.stage = ProbeStage.CREATE
            scope.create()
            progress.stage = ProbeStage.NAMESPACE_REFERENCE
            argv = fixture_argv()
            progress.stage = ProbeStage.BOOTSTRAP_SPAWN
            if (
                time.monotonic_ns() >= work_deadline
                or time.clock_gettime_ns(time.CLOCK_BOOTTIME) >= boot_ceiling - 5_000_000_000
            ):
                raise ContainmentError()
            process = subprocess.Popen(
                ("/usr/bin/python3", "-I", "-S", "-B", "-c", _BOOTSTRAP, *argv),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env={},
                close_fds=True,
            )
            child: OwnedChild | None = None
            try:
                try:
                    progress.stage = ProbeStage.PIDFD_OPEN
                    try:
                        child = OwnedChild(process)
                    except ChildEvidenceError as error:
                        if error.check == ChildCheck.PIDFD_WAIT:
                            progress.stage = ProbeStage.PIDFD_WAIT
                        raise
                    progress.stage = ProbeStage.SUPERVISOR_INIT
                    worker = FixtureWorker(owner, scope, process, child)
                    supervisor = CleanupSupervisor(
                        owner,
                        work_deadline,
                        session_deadline,
                        worker,
                        lambda: None,
                        worker.close_input,
                    )
                except BaseException:
                    # The gate has never been released. Keep the durable
                    # incident even if this best-effort local reap succeeds.
                    _abort_unreleased(
                        process,
                        child,
                        min(time.monotonic_ns() + 1_000_000_000, session_deadline),
                        boot_ceiling,
                    )
                    raise
                try:
                    progress.stage = ProbeStage.ATTACH_RELEASE
                    if time.monotonic_ns() >= work_deadline:
                        raise ContainmentError()
                    worker.release(work_deadline, boot_ceiling - 5_000_000_000)
                    progress.stage = ProbeStage.SUPERVISION
                    while True:
                        boot_now = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
                        if boot_now >= boot_ceiling:
                            raise ContainmentError()
                        if supervisor.state == CleanupState.ACTIVE and (
                            boot_now >= boot_ceiling - 5_000_000_000 or worker.leader_exited()
                        ):
                            supervisor.stop()
                        state = supervisor.poll()
                        if state == CleanupState.BLOCKED:
                            raise ContainmentError()
                        if state == CleanupState.CLEAN:
                            evidence = supervisor.clean_evidence
                            if evidence is None:
                                raise ContainmentError()
                            progress.stage = ProbeStage.RESOLVE
                            lease.resolve(evidence, supervisor.cleanup_deadline_ns)
                            return
                        time.sleep(0.02)
                finally:
                    worker.close_handles()
            finally:
                # No implicit Popen wait on failure; manager owns final fallback.
                for stream in (process.stdin, process.stdout):
                    if stream is not None:
                        stream.close()
        finally:
            lease.close()
    finally:
        scope.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Fixed rootless containment smoke; no inference")
    parser.add_argument("--owner", required=True)
    parser.add_argument("--incident-directory", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--confirm-synthetic", action="store_true")
    mode.add_argument("--preflight-only", action="store_true")
    args = parser.parse_args()
    progress = ProbeProgress()
    try:
        if args.preflight_only:
            preflight(args.owner, args.incident_directory, progress)
        else:
            run_fixture(args.owner, args.incident_directory, progress=progress)
    except Exception as error:
        check = error.check if type(error) is ContainmentError else ScopeCheck.UNSPECIFIED
        print(f"BLOCKED: stage={progress.stage.value} scope={check.value}; stop and reconcile")
        return 1
    if args.preflight_only:
        print("PASS: read-only containment preflight; worker NOT RUN")
    else:
        print("PASS: fixed containment smoke only; native qualification NOT RUN")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
