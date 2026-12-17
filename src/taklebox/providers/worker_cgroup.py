"""Linux cgroup v2 exclusive synthetic worker scope, not a general cgroup API."""

import errno
import os
import stat
import subprocess
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from taklebox.providers.worker_child import OwnedChild
from taklebox.providers.worker_incident import valid_owner

_CONTROLLERS = {"cpu", "memory", "pids"}
_MOUNT = "/sys/fs/cgroup"
_MAX_READ = 65536
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


class ScopeCheck(StrEnum):
    UNSPECIFIED = "unspecified"
    OWNER_ID = "owner-id"
    MEMBERSHIP = "membership"
    MOUNT = "mount"
    DIRECTORY = "directory"
    DELEGATION = "delegation"
    TOPOLOGY = "topology"
    CONTROLLERS = "controllers"
    INITIAL_MEMBERSHIP = "initial-membership"
    OUTER_LIMITS = "outer-limits"


class ContainmentError(RuntimeError):
    def __init__(self, check: ScopeCheck = ScopeCheck.UNSPECIFIED) -> None:
        super().__init__("exclusive cgroup or resource evidence unavailable")
        self.check = check if type(check) is ScopeCheck else ScopeCheck.UNSPECIFIED


@dataclass(frozen=True, slots=True)
class Limits:
    cpu: str
    memory: int
    tasks: int

    def fields(self) -> dict[str, str]:
        return {
            "cpu.max": self.cpu,
            "memory.max": str(self.memory),
            "memory.swap.max": "0",
            "pids.max": str(self.tasks),
        }


# Fixed small credential-free proof only; no native/model limit authorization.
OUTER = Limits("100000 100000", 128 * 1024**2, 16)
WORKER = Limits("50000 100000", 64 * 1024**2, 8)


class Profile(StrEnum):
    SMOKE = "smoke"
    LONG = "long"
    FULL = "full"

    @property
    def outer(self) -> Limits:
        # Owner overhead is outside the independently enforced worker cap.
        return Limits("500000 100000", 8320 * 1024**2, 80) if self == Profile.FULL else OUTER

    @property
    def worker(self) -> Limits:
        return Limits("400000 100000", 8 * 1024**3, 64) if self == Profile.FULL else WORKER


@dataclass(frozen=True, slots=True)
class Counters:
    cpu_usec: int
    throttled: int
    memory: int
    peak: int
    oom_kills: int
    pids_denied: int
    tasks: int


def membership(text: str) -> str:
    """Ignore v1 entries; require one unambiguous absolute v2 membership."""
    matches = [line[3:] for line in text.splitlines() if line.startswith("0::")]
    if len(matches) != 1:
        raise ContainmentError()
    value = matches[0]
    if (
        not value.startswith("/")
        or any(part in ("", ".", "..") for part in value[1:].split("/"))
        or "\x00" in value
    ):
        raise ContainmentError()
    return value


def mount_id(text: str) -> int:
    """Require the exact writable full-root cgroup2 mount with nsdelegate."""
    matches: list[int] = []
    for line in text.splitlines():
        before, separator, after = line.partition(" - ")
        left, right = before.split(), after.split()
        if len(left) < 6 or left[4] != _MOUNT:
            continue
        if (
            not separator
            or len(right) < 3
            or left[3] != "/"
            or right[0] != "cgroup2"
            or "rw" not in left[5].split(",")
            or not {"rw", "nsdelegate"} <= set(right[2].split(","))
            or not left[0].isdigit()
        ):
            raise ContainmentError()
        matches.append(int(left[0]))
    if len(matches) != 1:
        raise ContainmentError()
    return matches[0]


def _proc(path: str) -> str:
    with Path(path).open(encoding="ascii") as stream:
        value = stream.read(_MAX_READ + 1)
    if len(value) > _MAX_READ:
        raise ContainmentError()
    return value


def _read(fd: int, name: str) -> str:
    control = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
    try:
        with os.fdopen(control, "r", encoding="ascii", closefd=False) as stream:
            value = stream.read(_MAX_READ + 1)
        if len(value) > _MAX_READ:
            raise ContainmentError()
        return value.strip()
    finally:
        os.close(control)


def _write(fd: int, name: str, value: str) -> None:
    control = os.open(name, os.O_WRONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
    try:
        data = value.encode("ascii")
        if os.write(control, data) != len(data):
            raise ContainmentError()
    finally:
        os.close(control)


def _dirs(fd: int) -> set[str]:
    return {
        name
        for name in os.listdir(fd)
        if stat.S_ISDIR(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode)
    }


def _identity(fd: int) -> tuple[int, int]:
    info = os.fstat(fd)
    return info.st_dev, info.st_ino


def _pinned(fd: int, parent: int, name: str) -> None:
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if not stat.S_ISDIR(info.st_mode) or (info.st_dev, info.st_ino) != _identity(fd):
        raise ContainmentError()


def _mount_match(fd: int, expected: int) -> None:
    lines = _proc(f"/proc/self/fdinfo/{fd}").splitlines()
    matches = [line.split()[1:] for line in lines if line.startswith("mnt_id:")]
    if matches != [[str(expected)]]:
        raise ContainmentError()


def _check_fields(fd: int, fields: dict[str, str]) -> None:
    if any(_read(fd, name) != value for name, value in fields.items()):
        raise ContainmentError()


def _key(text: str, name: str) -> str:
    matches = [line.split()[1:] for line in text.splitlines() if line.split()[:1] == [name]]
    if len(matches) != 1 or len(matches[0]) != 1:
        raise ContainmentError()
    return matches[0][0]


def _manager_fields(
    unit: str, path: str, pid: int, profile: Profile = Profile.SMOKE
) -> dict[str, str]:
    fields = {
        "Id": unit,
        "ControlGroup": path,
        "MainPID": str(pid),
        "Transient": "yes",
        "Delegate": "yes",
        "DelegateSubgroup": "owner",
        "Type": "exec",
        "Restart": "no",
        "KillMode": "control-group",
        "NoNewPrivileges": "yes",
        "NotifyAccess": "none",
        "RuntimeMaxUSec": "10s",
        "TimeoutStopUSec": "2s",
    }
    if profile != Profile.SMOKE:
        fields.update(
            RuntimeMaxUSec="15min", NotifyAccess="main", WatchdogUSec="2s", WatchdogSignal="9"
        )
    return fields


def _validate_manager_reply(
    raw: bytes, unit: str, path: str, pid: int, profile: Profile = Profile.SMOKE
) -> None:
    """Strict matching of trusted local user-manager properties."""
    expected = _manager_fields(unit, path, pid, profile)
    if len(raw) > _MAX_READ:
        raise ContainmentError()
    values: dict[str, str] = {}
    for line in raw.decode("ascii").splitlines():
        name, separator, value = line.partition("=")
        if not separator or name in values:
            raise ContainmentError()
        values[name] = value
    controllers = values.pop("DelegateControllers", "").split()
    if values != expected or sorted(controllers) != sorted(_CONTROLLERS):
        raise ContainmentError()


def _manager_delegation(unit: str, path: str, pid: int, profile: Profile = Profile.SMOKE) -> None:
    """Query only the current exact unit via the local same-UID user manager.

    The fixed trusted systemctl child is reaped before sole-owner readback.
    No inherited bus address, pager, credentials or arbitrary command.
    Manager configuration is necessary but not kernel enforcement evidence.
    """
    properties = (*_manager_fields(unit, path, pid, profile), "DelegateControllers")
    result = subprocess.run(
        (
            "/usr/bin/systemctl",
            "--user",
            "--no-pager",
            "--no-ask-password",
            "--all",
            *(f"--property={name}" for name in properties),
            "show",
            "--",
            unit,
        ),
        env={
            "PATH": "/usr/bin:/bin",
            "LC_ALL": "C",
            "XDG_RUNTIME_DIR": f"/run/user/{os.geteuid()}",
            "SYSTEMD_COLORS": "0",
        },
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=1.0,
        check=True,
    )
    _validate_manager_reply(result.stdout, unit, path, pid, profile)


def _verify_delegation(
    root: int, unit: str, path: str, pid: int, profile: Profile = Profile.SMOKE
) -> None:
    # systemd 259.9 applies the delegation xattr only from the system manager.
    # Missing data is not a negative assertion. Other errors or contradictions
    # remain fatal, and the user-manager receipt is required even if present.
    try:
        marker = os.getxattr(root, "user.delegate")
    except OSError as error:
        if error.errno != errno.ENODATA:
            raise ContainmentError() from None
    else:
        if marker != b"1":
            raise ContainmentError()
    if profile == Profile.SMOKE:
        _manager_delegation(unit, path, pid)
    else:
        _manager_delegation(unit, path, pid, profile)
    if not os.access(".", os.W_OK | os.X_OK, dir_fd=root, effective_ids=True):
        raise ContainmentError()
    for name in ("cgroup.procs", "cgroup.subtree_control"):
        if not os.access(name, os.W_OK, dir_fd=root, effective_ids=True):
            raise ContainmentError()


class ExclusiveScope:
    """Only a new worker leaf beneath the current dedicated systemd unit.

    No path/PID supplied by a model; no adoption, arbitrary group kill, or
    fallback. Operator must launch the trusted owner as the sole main process
    of a new transient Delegate service with the reviewed outer properties.
    Exact user-manager properties and kernel mount/membership/readbacks are
    required; a present delegation xattr must agree. A same-UID
    malicious peer or compromised host is outside this trust model.
    """

    def __init__(self, owner: str, profile: Profile = Profile.SMOKE) -> None:
        if type(profile) is not Profile:
            raise ContainmentError()
        self.profile = profile
        if not valid_owner(owner):
            raise ContainmentError(ScopeCheck.OWNER_ID)
        self._pid = os.getpid()
        self._root = -1
        self._owner = -1
        self._worker = -1
        self._attached = False
        check = ScopeCheck.MEMBERSHIP
        try:
            self._path = membership(_proc("/proc/self/cgroup"))
            unit = f"taklebox-proof-{owner}.service"
            if not self._path.endswith(f"/{unit}/owner"):
                raise ContainmentError()
            check = ScopeCheck.MOUNT
            self._mount_id = mount_id(_proc("/proc/self/mountinfo"))
            self._root = os.open(_MOUNT, _DIR)
            _mount_match(self._root, self._mount_id)
            check = ScopeCheck.DIRECTORY
            for component in self._path[1:].split("/")[:-1]:
                next_fd = os.open(component, _DIR, dir_fd=self._root)
                os.close(self._root)
                self._root = next_fd
                _mount_match(self._root, self._mount_id)
            self._owner = os.open("owner", _DIR, dir_fd=self._root)
            _mount_match(self._owner, self._mount_id)
            self._verify_owner()
            check = ScopeCheck.DELEGATION
            _verify_delegation(self._root, unit, self._path[:-6], self._pid, profile)
            self._verify_owner()
            check = ScopeCheck.TOPOLOGY
            if (
                _dirs(self._root) != {"owner"}
                or _dirs(self._owner)
                or _read(self._root, "cgroup.type") != "domain"
            ):
                raise ContainmentError()
            check = ScopeCheck.CONTROLLERS
            if not _CONTROLLERS <= set(_read(self._root, "cgroup.controllers").split()) or _read(
                self._root, "cgroup.subtree_control"
            ):
                raise ContainmentError()
            check = ScopeCheck.INITIAL_MEMBERSHIP
            if _read(self._root, "cgroup.procs") or _read(self._owner, "cgroup.procs") != str(
                self._pid
            ):
                raise ContainmentError()
            check = ScopeCheck.OUTER_LIMITS
            _check_fields(self._root, self.profile.outer.fields())
        except BaseException as error:
            self.close()
            if isinstance(error, Exception):
                raise ContainmentError(check) from None
            raise

    def _verify_owner(self) -> None:
        if (
            self._root < 0
            or self._owner < 0
            or os.getpid() != self._pid
            or membership(_proc("/proc/self/cgroup")) != self._path
        ):
            raise ContainmentError()
        _mount_match(self._root, self._mount_id)
        _pinned(self._owner, self._root, "owner")

    def create(self) -> None:
        """Fresh leaf only; failure leaves the unit for external containment."""
        self._verify_owner()
        if self._worker >= 0 or _dirs(self._root) != {"owner"}:
            raise ContainmentError()
        if _read(self._root, "cgroup.procs") or _read(self._owner, "cgroup.procs") != str(
            self._pid
        ):
            raise ContainmentError()
        _write(self._root, "cgroup.subtree_control", "+cpu +memory +pids")
        if set(_read(self._root, "cgroup.subtree_control").split()) != _CONTROLLERS:
            raise ContainmentError()
        os.mkdir("worker", dir_fd=self._root)
        self._worker = os.open("worker", _DIR, dir_fd=self._root)
        _mount_match(self._worker, self._mount_id)
        self._verify_worker()
        if not self.empty():
            raise ContainmentError()
        fields = self._worker_fields()
        for name, value in fields.items():
            _write(self._worker, name, value)
        _check_fields(self._worker, fields)

    def _worker_fields(self) -> dict[str, str]:
        return self.profile.worker.fields() | {
            "memory.oom.group": "1",
            "cgroup.max.descendants": "0",
            "cgroup.max.depth": "0",
        }

    def _verify_worker(self) -> None:
        self._verify_owner()
        if self._worker < 0 or _dirs(self._root) != {"owner", "worker"}:
            raise ContainmentError()
        _pinned(self._worker, self._root, "worker")
        _mount_match(self._worker, self._mount_id)
        if _read(self._worker, "cgroup.type") != "domain" or _dirs(self._worker):
            raise ContainmentError()

    def attach(self, child: OwnedChild) -> None:
        """Move only a trusted, gated direct child before releasing its bootstrap."""
        self._verify_worker()
        if self._attached or not self.empty():
            raise ContainmentError()
        pid = child.live_pid()
        if membership(_proc(f"/proc/{pid}/cgroup")) != self._path or set(
            _read(self._owner, "cgroup.procs").split()
        ) != {str(self._pid), str(pid)}:
            raise ContainmentError()
        _check_fields(self._worker, self._worker_fields())
        _write(self._worker, "cgroup.procs", str(pid))
        self._attached = True
        if (
            child.live_pid() != pid
            or membership(_proc(f"/proc/{pid}/cgroup")) != self._path[:-5] + "worker"
            or _read(self._worker, "cgroup.procs") != str(pid)
            or _read(self._owner, "cgroup.procs") != str(self._pid)
        ):
            raise ContainmentError()

    def counters(self) -> Counters:
        """Read the attached leaf only. A missing counter is never a zero."""
        self._verify_worker()
        _check_fields(self._root, self.profile.outer.fields())
        _check_fields(self._worker, self._worker_fields())
        cpu = _read(self._worker, "cpu.stat")
        return Counters(
            int(_key(cpu, "usage_usec")),
            int(_key(cpu, "nr_throttled")),
            int(_read(self._worker, "memory.current")),
            int(_read(self._worker, "memory.peak")),
            int(_key(_read(self._worker, "memory.events.local"), "oom_kill")),
            int(_key(_read(self._worker, "pids.events"), "max")),
            int(_read(self._worker, "pids.current")),
        )

    def kill(self) -> None:
        """Recursive kill only on our pinned new leaf; never parent/shared scope."""
        self._verify_worker()
        _write(self._worker, "cgroup.kill", "1")

    def empty(self) -> bool:
        self._verify_worker()
        return (
            _key(_read(self._worker, "cgroup.events"), "populated") == "0"
            and _key(_read(self._worker, "cgroup.stat"), "nr_descendants") == "0"
            and not _read(self._worker, "cgroup.procs")
            and not _read(self._worker, "cgroup.threads")
            and _read(self._worker, "pids.current") == "0"
        )

    def remove(self) -> None:
        if not self.empty():
            raise ContainmentError()
        _pinned(self._worker, self._root, "worker")
        os.rmdir("worker", dir_fd=self._root)
        os.close(self._worker)
        self._worker = -1

    def close(self) -> None:
        """Close handles only, not a cleanup claim; owner retains incident block."""
        for fd in (self._worker, self._owner, self._root):
            if fd >= 0:
                os.close(fd)
        self._worker = self._owner = self._root = -1
