"""Offline containment policy, incident and read-only identity regressions."""

import errno
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from taklebox.providers.worker_cgroup import (
    OUTER,
    WORKER,
    ContainmentError,
    ExclusiveScope,
    ScopeCheck,
    _manager_delegation,
    _validate_manager_reply,
    _verify_delegation,
    membership,
    mount_id,
)
from taklebox.providers.worker_child import ChildCheck, ChildEvidenceError, OwnedChild
from taklebox.providers.worker_incident import IncidentError, IncidentLease
from taklebox.providers.worker_owner import HEARTBEAT_NS, OwnerError, OwnerWatchdog
from taklebox.providers.worker_probe import (
    ProbeProgress,
    ProbeStage,
    _abort_unreleased,
    fixture_argv,
    main,
    preflight,
    run_fixture,
)
from taklebox.providers.worker_supervision import CleanupEvidence, CleanupState

OWNER = "a" * 64
OTHER = "b" * 64
MARKER = "unresolved-worker"
MEMBERSHIP = "/user.slice/unit.service/owner"
MOUNT = "42 21 0:28 / /sys/fs/cgroup rw,nosuid,nodev,noexec - cgroup2 cgroup rw,nsdelegate"


def private_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "incident"
    directory.mkdir(mode=0o700)
    return directory


def evidence(owner: str = OWNER, *, complete: bool = True) -> CleanupEvidence:
    return CleanupEvidence(owner, True, complete, True, True, True)


def test_v2_membership_ignores_legacy_net_cls() -> None:
    assert membership(f"1:net_cls:/\n0::{MEMBERSHIP}\n") == MEMBERSHIP


@pytest.mark.parametrize(
    "value",
    ["1:net_cls:/", "0::/", "0::relative", "0::/a/../b", "0::/a//b", "0::/a\n0::/b"],
)
def test_invalid_membership(value: str) -> None:
    with pytest.raises(ContainmentError):
        membership(value)


def test_writable_full_root_mount_identity() -> None:
    assert mount_id(MOUNT) == 42


@pytest.mark.parametrize(
    "value",
    [
        MOUNT.replace("rw,nosuid", "ro,nosuid"),
        MOUNT.replace("cgroup2", "cgroup"),
        MOUNT.replace("rw,nsdelegate", "rw"),
        MOUNT.replace(" / /sys/fs", " /partial /sys/fs"),
        MOUNT + "\n" + MOUNT,
    ],
)
def test_wrong_mount_refused(value: str) -> None:
    with pytest.raises(ContainmentError):
        mount_id(value)


def test_shared_scope_refused_before_opening_or_mutating() -> None:
    with (
        patch("taklebox.providers.worker_cgroup._proc", return_value="0::/shared/owner"),
        patch("taklebox.providers.worker_cgroup._write") as write,
        pytest.raises(ContainmentError) as caught,
    ):
        ExclusiveScope(OWNER)
    assert caught.value.check == ScopeCheck.MEMBERSHIP
    write.assert_not_called()


def test_fixed_limits_and_isolation_arguments() -> None:
    assert OUTER.fields() == {
        "cpu.max": "100000 100000",
        "memory.max": "134217728",
        "memory.swap.max": "0",
        "pids.max": "16",
    }
    assert WORKER.fields() == {
        "cpu.max": "50000 100000",
        "memory.max": "67108864",
        "memory.swap.max": "0",
        "pids.max": "8",
    }
    argv = fixture_argv()
    assert argv[0] == "/usr/bin/bwrap"
    for flag in (
        "--unshare-user",
        "--disable-userns",
        "--unshare-pid",
        "--unshare-net",
        "--unshare-cgroup",
        "--die-with-parent",
        "--clearenv",
        "--remount-ro",
    ):
        assert flag in argv
    assert "--bind" not in argv
    assert "--dev" not in argv
    assert "--share-net" not in argv


def test_lease_excludes_concurrent_owner_then_allows_clean_reuse(tmp_path: Path) -> None:
    directory = private_dir(tmp_path)
    lease = IncidentLease(directory, OWNER)
    try:
        assert (directory / MARKER).read_text() == OWNER + "\n"
        with pytest.raises(IncidentError):
            IncidentLease(directory, OTHER)
        lease.resolve(evidence(), 100, clock=lambda: 1)
        assert not (directory / MARKER).exists()
        with pytest.raises(IncidentError):
            IncidentLease(directory, OTHER)
    finally:
        lease.close()
    second = IncidentLease(directory, OTHER)
    try:
        second.resolve(evidence(OTHER), 100, clock=lambda: 1)
    finally:
        second.close()


@pytest.mark.parametrize("kind", ["interlock", "unknown", "symlink", "directory"])
def test_nonempty_incident_directory_blocks_acquisition(tmp_path: Path, kind: str) -> None:
    directory = private_dir(tmp_path)
    entry = directory / (".reconciliation-incomplete" if kind == "interlock" else "unexpected")
    if kind == "symlink":
        entry.symlink_to(tmp_path / "missing")
    elif kind == "directory":
        entry.mkdir()
    else:
        entry.write_text("preserve evidence")
    with pytest.raises(IncidentError):
        IncidentLease(directory, OWNER)
    assert list(directory.iterdir()) == [entry]
    assert not (directory / MARKER).exists()


def test_incident_listing_failure_refuses_acquisition(tmp_path: Path) -> None:
    directory = private_dir(tmp_path)
    with (
        patch("taklebox.providers.worker_incident.os.listdir", side_effect=OSError()),
        pytest.raises(IncidentError),
    ):
        IncidentLease(directory, OWNER)
    assert not list(directory.iterdir())


def test_unexpected_entry_prevents_resolution(tmp_path: Path) -> None:
    directory = private_dir(tmp_path)
    lease = IncidentLease(directory, OWNER)
    try:
        hold = directory / ".reconciliation-incomplete"
        hold.write_text("preserve evidence")
        with pytest.raises(IncidentError):
            lease.resolve(evidence(), 100, clock=lambda: 1)
        assert (directory / MARKER).read_text() == OWNER + "\n"
        assert hold.read_text() == "preserve evidence"
    finally:
        lease.close()
    with pytest.raises(IncidentError):
        IncidentLease(directory, OTHER)


def test_incomplete_or_late_evidence_never_clears(tmp_path: Path) -> None:
    directory = private_dir(tmp_path)
    lease = IncidentLease(directory, OWNER)
    try:
        for item in (evidence(OTHER), evidence(complete=False)):
            with pytest.raises(IncidentError):
                lease.resolve(item, 100, clock=lambda: 1)
        with pytest.raises(IncidentError):
            lease.resolve(evidence(), 100, clock=lambda: 100)
    finally:
        lease.close()
    assert (directory / MARKER).exists()
    with pytest.raises(IncidentError):
        IncidentLease(directory, OTHER)


def test_symlink_marker_and_nonprivate_directory_refused(tmp_path: Path) -> None:
    directory = private_dir(tmp_path)
    target = tmp_path / "untouched"
    target.write_text("fixture")
    (directory / MARKER).symlink_to(target)
    with pytest.raises(IncidentError):
        IncidentLease(directory, OWNER)
    assert target.read_text() == "fixture"
    directory.chmod(0o755)
    with pytest.raises(IncidentError):
        IncidentLease(directory, OWNER)


def test_replaced_marker_cannot_be_resolved(tmp_path: Path) -> None:
    directory = private_dir(tmp_path)
    lease = IncidentLease(directory, OWNER)
    try:
        (directory / MARKER).rename(directory / "old")
        (directory / MARKER).write_text(OWNER + "\n")
        (directory / MARKER).chmod(0o600)
        with pytest.raises(IncidentError):
            lease.resolve(evidence(), 100, clock=lambda: 1)
    finally:
        lease.close()
    with pytest.raises(IncidentError):
        IncidentLease(directory, OTHER)


def test_actual_owner_exit_leaves_unresolved_marker(tmp_path: Path) -> None:
    directory = private_dir(tmp_path)
    script = (
        "import os,sys; from pathlib import Path; "
        "from taklebox.providers.worker_incident import IncidentLease; "
        "lease=IncidentLease(Path(sys.argv[1]),sys.argv[2]); os._exit(0)"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", script, str(directory), OWNER],
        check=False,
        timeout=10,
        env={},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    assert result.returncode == 0
    assert (directory / MARKER).read_text() == OWNER + "\n"
    with pytest.raises(IncidentError):
        IncidentLease(directory, OTHER)


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000_000
        self.boot = self.now

    def monotonic(self) -> int:
        return self.now

    def boottime(self) -> int:
        return self.boot


class Driver:
    def __init__(self) -> None:
        self.events: list[str] = []
        self.clean = False

    def request_abort(self) -> None:
        self.events.append("abort")

    def terminate(self) -> None:
        self.events.append("term")

    def kill(self) -> None:
        self.events.append("kill")

    def observe(self) -> CleanupEvidence:
        return evidence(complete=self.clean)


def watchdog(lease: IncidentLease, driver: Driver, clock: Clock) -> OwnerWatchdog:
    return OwnerWatchdog(
        lease,
        driver,
        clock.now + 10_000_000_000,
        clock.now + 15_000_000_000,
        lambda: driver.events.append("results"),
        lambda: driver.events.append("transport"),
        clock=clock.monotonic,
        boottime=clock.boottime,
    )


def test_lifetime_loss_counts_from_last_heartbeat(tmp_path: Path) -> None:
    lease = IncidentLease(private_dir(tmp_path), OWNER)
    try:
        clock, driver = Clock(), Driver()
        owner = watchdog(lease, driver, clock)
        clock.now += 100_000_000
        owner.heartbeat()
        last = clock.now
        clock.now += 200_000_000
        owner.lost_executor()
        assert owner.supervisor.cleanup_deadline_ns == last + 5_000_000_000
        assert driver.events == ["results", "transport", "abort"]
        clock.now = last + 1_000_000_000
        assert owner.poll() == CleanupState.TERMINATE
        clock.now = last + 3_000_000_000
        assert owner.poll() == CleanupState.KILL
        clock.now = last + 5_000_000_000
        driver.clean = True
        assert owner.poll() == CleanupState.BLOCKED
        assert owner.blocked
    finally:
        lease.close()
    assert (tmp_path / "incident" / MARKER).exists()


def test_heartbeat_timeout_and_clean_evidence(tmp_path: Path) -> None:
    directory = private_dir(tmp_path)
    lease = IncidentLease(directory, OWNER)
    try:
        clock, driver = Clock(), Driver()
        owner = watchdog(lease, driver, clock)
        clock.now += HEARTBEAT_NS
        assert owner.poll() == CleanupState.ABORT
        with pytest.raises(OwnerError):
            owner.heartbeat()
        driver.clean = True
        assert owner.poll() == CleanupState.CLEAN
        assert owner.poll() == CleanupState.CLEAN
        assert not (directory / MARKER).exists()
    finally:
        lease.close()


def test_suspend_ceiling_blocks_even_when_monotonic_has_not_advanced(tmp_path: Path) -> None:
    directory = private_dir(tmp_path)
    lease = IncidentLease(directory, OWNER)
    try:
        clock, driver = Clock(), Driver()
        owner = watchdog(lease, driver, clock)
        clock.boot += 15_000_000_000
        assert owner.poll() == CleanupState.BLOCKED
        assert owner.blocked
        assert (directory / MARKER).exists()
    finally:
        lease.close()


def test_pinned_leaf_writes_and_refuses_replacement(tmp_path: Path) -> None:
    """Ordinary temporary files emulate readbacks; never write real cgroups."""
    mount = tmp_path / "mount"
    root = mount / f"taklebox-proof-{OWNER}.service"
    owner = root / "owner"
    owner.mkdir(parents=True)
    current = f"/{root.name}/owner"
    pid = os.getpid()
    child_pid = pid + 1
    writes: list[tuple[str, str]] = []
    attached = False

    def put(directory: Path, fields: dict[str, str]) -> None:
        for name, value in fields.items():
            (directory / name).write_text(value, encoding="ascii")

    put(
        root,
        OUTER.fields()
        | {
            "cgroup.type": "domain",
            "cgroup.controllers": "cpu memory pids",
            "cgroup.subtree_control": "",
            "cgroup.procs": "",
        },
    )
    put(owner, {"cgroup.procs": str(pid)})

    def proc(path: str) -> str:
        if path == "/proc/self/mountinfo":
            return MOUNT
        if path == "/proc/self/cgroup":
            return f"0::{current}"
        if path == f"/proc/{child_pid}/cgroup":
            return f"0::{current[:-5] + 'worker' if attached else current}"
        raise AssertionError("unexpected proc read")

    def write(fd: int, name: str, value: str) -> None:
        nonlocal attached
        directory = Path(os.readlink(f"/proc/self/fd/{fd}"))
        assert directory in (root, root / "worker")
        writes.append((name, value))
        if name == "cgroup.subtree_control":
            assert directory == root
            value = "cpu memory pids"
        if name == "cgroup.procs":
            assert directory == root / "worker"
            assert value == str(child_pid)
            attached = True
            put(owner, {"cgroup.procs": str(pid)})
        put(directory, {name: value})

    mkdir = os.mkdir

    def make_leaf(name: str, *, dir_fd: int) -> None:
        assert Path(os.readlink(f"/proc/self/fd/{dir_fd}")) == root
        assert name == "worker"
        mkdir(name, dir_fd=dir_fd)
        put(
            root / name,
            {
                "cgroup.type": "domain",
                "cgroup.events": "populated 0",
                "cgroup.stat": "nr_descendants 0",
                "cgroup.procs": "",
                "cgroup.threads": "",
                "pids.current": "0",
            },
        )

    child = Mock(spec=OwnedChild)
    child.live_pid.return_value = child_pid
    with (
        patch("taklebox.providers.worker_cgroup._MOUNT", str(mount)),
        patch("taklebox.providers.worker_cgroup.mount_id", return_value=42),
        patch("taklebox.providers.worker_cgroup._proc", side_effect=proc),
        patch("taklebox.providers.worker_cgroup._mount_match"),
        patch(
            "taklebox.providers.worker_cgroup.os.getxattr",
            side_effect=OSError(errno.ENODATA, "missing"),
        ),
        patch("taklebox.providers.worker_cgroup._manager_delegation") as manager,
        patch("taklebox.providers.worker_cgroup._write", side_effect=write),
        patch("taklebox.providers.worker_cgroup.os.mkdir", side_effect=make_leaf),
    ):
        with (
            patch(
                "taklebox.providers.worker_cgroup.os.getxattr",
                side_effect=OSError("private-path-canary"),
            ),
            pytest.raises(ContainmentError) as caught,
        ):
            ExclusiveScope(OWNER)
        assert caught.value.check == ScopeCheck.DELEGATION
        assert not writes
        scope = ExclusiveScope(OWNER)
        try:
            manager.assert_called_once_with(root.name, current[:-6], pid)
            scope.create()
            assert scope.empty()
            put(owner, {"cgroup.procs": f"{pid}\n{child_pid}"})
            scope.attach(child)
            assert attached
            assert writes[-1] == ("cgroup.procs", str(child_pid))
            scope.kill()
            assert writes[-1] == ("cgroup.kill", "1")
            worker = root / "worker"
            worker.rename(tmp_path / "old-worker")
            mkdir(worker)
            # Even a same-name replacement is not the pinned directory.
            before = writes.copy()
            with pytest.raises(ContainmentError):
                scope.kill()
            assert writes == before
        finally:
            scope.close()


def test_suspend_reserves_final_five_seconds_for_cleanup(tmp_path: Path) -> None:
    directory = private_dir(tmp_path)
    lease = IncidentLease(directory, OWNER)
    try:
        clock, driver = Clock(), Driver()
        owner = watchdog(lease, driver, clock)
        clock.boot += 10_000_000_000
        assert owner.poll() == CleanupState.ABORT
        assert driver.events == ["results", "transport", "abort"]
        with pytest.raises(OwnerError):
            owner.heartbeat()
        assert (directory / MARKER).exists()
    finally:
        lease.close()


def test_preflight_never_acquires_or_launches(tmp_path: Path) -> None:
    directory = private_dir(tmp_path)
    progress = ProbeProgress()
    with (
        patch("taklebox.providers.worker_probe._check_storage"),
        patch("taklebox.providers.worker_probe.require_owner_runtime"),
        patch("taklebox.providers.worker_probe.ExclusiveScope") as scope,
        patch("taklebox.providers.worker_probe.IncidentLease") as lease,
        patch("taklebox.providers.worker_probe.subprocess.Popen") as launch,
    ):
        preflight(OWNER, directory, progress)
        assert progress.stage == ProbeStage.INCIDENT
        scope.return_value.close.assert_called_once()
        scope.return_value.create.assert_not_called()
        scope.return_value.attach.assert_not_called()
        lease.assert_not_called()
        launch.assert_not_called()
        (directory / MARKER).write_text("unresolved")
        with pytest.raises(ContainmentError):
            preflight(OWNER, directory, progress)
        assert (directory / MARKER).read_text() == "unresolved"
        lease.assert_not_called()
        launch.assert_not_called()


def test_preflight_failure_reports_fixed_scope_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = private_dir(tmp_path)
    args = [
        "worker_probe",
        "--preflight-only",
        "--owner",
        OWNER,
        "--incident-directory",
        str(directory),
    ]
    with (
        patch.object(sys, "argv", args),
        patch("taklebox.providers.worker_probe._check_storage"),
        patch("taklebox.providers.worker_probe.require_owner_runtime"),
        patch(
            "taklebox.providers.worker_probe.ExclusiveScope",
            side_effect=ContainmentError(ScopeCheck.DELEGATION),
        ),
        patch("taklebox.providers.worker_probe.run_fixture") as launch,
    ):
        assert main() == 1
        launch.assert_not_called()
    assert capsys.readouterr().out == "BLOCKED: stage=scope scope=delegation; stop and reconcile\n"


def test_preflight_does_not_echo_exception_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = [
        "worker_probe",
        "--preflight-only",
        "--owner",
        OWNER,
        "--incident-directory",
        str(tmp_path),
    ]
    with (
        patch.object(sys, "argv", args),
        patch(
            "taklebox.providers.worker_probe._check_storage",
            side_effect=OSError("private-path-canary"),
        ),
    ):
        assert main() == 1
    expected = "BLOCKED: stage=storage scope=unspecified; stop and reconcile\n"
    assert capsys.readouterr().out == expected


UNIT = f"taklebox-proof-{OWNER}.service"
GROUP = f"/user.slice/{UNIT}"
PID = 12345


def manager_reply() -> bytes:
    return (
        f"Id={UNIT}\nControlGroup={GROUP}\nMainPID={PID}\n"
        "Transient=yes\nDelegate=yes\nDelegateControllers=cpu memory pids\n"
        "DelegateSubgroup=owner\nType=exec\nRestart=no\nKillMode=control-group\n"
        "NoNewPrivileges=yes\nNotifyAccess=none\nRuntimeMaxUSec=10s\nTimeoutStopUSec=2s\n"
    ).encode("ascii")


def test_manager_reply_requires_exact_properties() -> None:
    _validate_manager_reply(manager_reply(), UNIT, GROUP, PID)
    _validate_manager_reply(
        manager_reply().replace(b"cpu memory pids", b"pids cpu memory"), UNIT, GROUP, PID
    )


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b"Delegate=yes", b"Delegate=no"),
        (b"DelegateControllers=cpu memory pids", b"DelegateControllers=cpu pids"),
        (b"cpu memory pids", b"cpu memory pids io"),
        (b"cpu memory pids", b"cpu memory pids cpu"),
        (b"DelegateSubgroup=owner", b"DelegateSubgroup=other"),
        (b"MainPID=12345", b"MainPID=12346"),
        (b"Transient=yes", b"Transient=no"),
        (b"Restart=no", b"Restart=always"),
        (b"KillMode=control-group", b"KillMode=process"),
        (b"NoNewPrivileges=yes", b"NoNewPrivileges=no"),
        (b"RuntimeMaxUSec=10s", b"RuntimeMaxUSec=infinity"),
        (b"TimeoutStopUSec=2s", b"TimeoutStopUSec=20s"),
        (b"NotifyAccess=none", b"NotifyAccess=all"),
        (b"Type=exec", b"Type=simple"),
        (b"Delegate=yes\n", b""),
        (b"Delegate=yes", b"Delegate=yes\nDelegate=yes"),
        (b"Delegate=yes", b"Delegate=yes\nUnexpected=field"),
        (UNIT.encode("ascii"), b"unrelated.service"),
    ],
)
def test_manager_reply_refuses_mismatch(old: bytes, new: bytes) -> None:
    with pytest.raises(ContainmentError):
        _validate_manager_reply(manager_reply().replace(old, new), UNIT, GROUP, PID)


def test_manager_query_uses_only_local_read_only_command() -> None:
    with patch("taklebox.providers.worker_cgroup.subprocess.run") as query:
        query.return_value = subprocess.CompletedProcess([], 0, manager_reply())
        _manager_delegation(UNIT, GROUP, PID)
    args, kwargs = query.call_args
    assert args[0][0] == "/usr/bin/systemctl"
    assert args[0][-3:] == ("show", "--", UNIT)
    assert "--user" in args[0]
    assert kwargs["timeout"] == 1.0
    assert kwargs["check"] is True
    assert kwargs["env"]["XDG_RUNTIME_DIR"] == f"/run/user/{os.geteuid()}"
    assert "DBUS_SESSION_BUS_ADDRESS" not in kwargs["env"]


@pytest.mark.parametrize("marker", [b"1", OSError(errno.ENODATA, "absent")])
def test_manager_attestation_required_even_with_positive_marker(
    marker: bytes | OSError,
) -> None:
    with (
        patch("taklebox.providers.worker_cgroup.os.getxattr") as attribute,
        patch("taklebox.providers.worker_cgroup._manager_delegation") as manager,
        patch("taklebox.providers.worker_cgroup.os.access", return_value=True),
    ):
        if isinstance(marker, OSError):
            attribute.side_effect = marker
        else:
            attribute.return_value = marker
        _verify_delegation(42, UNIT, GROUP, PID)
        manager.assert_called_once_with(UNIT, GROUP, PID)
        manager.side_effect = subprocess.TimeoutExpired("systemctl", 1)
        with pytest.raises(subprocess.TimeoutExpired):
            _verify_delegation(42, UNIT, GROUP, PID)


@pytest.mark.parametrize("marker", [b"0", b"", b"1\x00", OSError(errno.EACCES, "denied")])
def test_contradictory_or_unreadable_marker_refused(marker: bytes | OSError) -> None:
    with (
        patch("taklebox.providers.worker_cgroup.os.getxattr") as attribute,
        patch("taklebox.providers.worker_cgroup._manager_delegation") as manager,
        pytest.raises(ContainmentError),
    ):
        if isinstance(marker, OSError):
            attribute.side_effect = marker
        else:
            attribute.return_value = marker
        _verify_delegation(42, UNIT, GROUP, PID)
    manager.assert_not_called()


def test_manager_attestation_does_not_replace_kernel_access_checks() -> None:
    with (
        patch("taklebox.providers.worker_cgroup.os.getxattr", return_value=b"1"),
        patch("taklebox.providers.worker_cgroup._manager_delegation"),
        patch("taklebox.providers.worker_cgroup.os.access", return_value=False),
        pytest.raises(ContainmentError),
    ):
        _verify_delegation(42, UNIT, GROUP, PID)


@pytest.mark.parametrize("read_only", [True, False])
def test_owner_runtime_refusal_precedes_ownership(tmp_path: Path, read_only: bool) -> None:
    directory = private_dir(tmp_path)
    progress = ProbeProgress()
    with (
        patch("taklebox.providers.worker_probe._check_storage"),
        patch(
            "taklebox.providers.worker_probe.require_owner_runtime",
            side_effect=ChildEvidenceError(),
        ),
        patch("taklebox.providers.worker_probe.ExclusiveScope") as scope,
        patch("taklebox.providers.worker_probe.IncidentLease") as lease,
        patch("taklebox.providers.worker_probe.subprocess.Popen") as launch,
        pytest.raises(ChildEvidenceError),
    ):
        if read_only:
            preflight(OWNER, directory, progress)
        else:
            run_fixture(OWNER, directory, progress=progress)
    assert progress.stage == ProbeStage.OWNER_RUNTIME
    scope.assert_not_called()
    lease.assert_not_called()
    launch.assert_not_called()
    assert not list(directory.iterdir())


@pytest.mark.parametrize("pinned", [False, True])
def test_unreleased_cleanup_reaps_without_pid_signals(pinned: bool) -> None:
    process = Mock(spec=subprocess.Popen)
    process.stdin = Mock()
    process.stdout = Mock()
    process.poll.return_value = 2
    child = Mock(spec=OwnedChild) if pinned else None
    if child is not None:
        child.reap_if_exited.return_value = True
    with (
        patch("taklebox.providers.worker_probe.time.monotonic_ns", return_value=1),
        patch("taklebox.providers.worker_probe.time.clock_gettime_ns", return_value=1),
    ):
        _abort_unreleased(process, child, 100, 100)
    process.stdin.close.assert_called_once()
    process.stdin.write.assert_not_called()
    process.stdout.close.assert_called_once()
    process.kill.assert_not_called()
    process.terminate.assert_not_called()
    if child is None:
        process.poll.assert_called_once()
    else:
        process.poll.assert_not_called()
        child.reap_if_exited.assert_called_once()
        child.close.assert_called_once()
        child.kill.assert_not_called()


@pytest.mark.parametrize(
    ("check", "stage"),
    [
        (ChildCheck.PIDFD_OPEN, ProbeStage.PIDFD_OPEN),
        (ChildCheck.PIDFD_WAIT, ProbeStage.PIDFD_WAIT),
    ],
)
def test_partial_bootstrap_keeps_incident(
    tmp_path: Path, check: ChildCheck, stage: ProbeStage
) -> None:
    directory = private_dir(tmp_path)
    process = Mock(spec=subprocess.Popen)
    process.stdin = Mock()
    process.stdout = Mock()
    process.poll.return_value = 2
    progress = ProbeProgress()
    with (
        patch("taklebox.providers.worker_probe._check_storage"),
        patch("taklebox.providers.worker_probe.require_owner_runtime"),
        patch("taklebox.providers.worker_probe.ExclusiveScope") as scope,
        patch("taklebox.providers.worker_probe.fixture_argv", return_value=("/usr/bin/bwrap",)),
        patch("taklebox.providers.worker_probe.subprocess.Popen", return_value=process),
        patch("taklebox.providers.worker_probe.OwnedChild", side_effect=ChildEvidenceError(check)),
        pytest.raises(ChildEvidenceError),
    ):
        run_fixture(OWNER, directory, progress=progress)
    assert progress.stage == stage
    assert (directory / MARKER).read_text() == OWNER + "\n"
    process.stdin.write.assert_not_called()
    process.poll.assert_called_once()
    scope.return_value.attach.assert_not_called()
    scope.return_value.close.assert_called_once()


@pytest.mark.parametrize("stage", [ProbeStage.NAMESPACE_REFERENCE, ProbeStage.BOOTSTRAP_SPAWN])
def test_bootstrap_refusal_before_child_creation(tmp_path: Path, stage: ProbeStage) -> None:
    directory = private_dir(tmp_path)
    progress = ProbeProgress()
    with (
        patch("taklebox.providers.worker_probe._check_storage"),
        patch("taklebox.providers.worker_probe.require_owner_runtime"),
        patch("taklebox.providers.worker_probe.ExclusiveScope") as scope,
        patch(
            "taklebox.providers.worker_probe.fixture_argv", return_value=("/usr/bin/bwrap",)
        ) as argv,
        patch("taklebox.providers.worker_probe.subprocess.Popen", side_effect=OSError()) as spawn,
        patch("taklebox.providers.worker_probe.OwnedChild") as own,
        pytest.raises(OSError),
    ):
        if stage == ProbeStage.NAMESPACE_REFERENCE:
            argv.side_effect = OSError()
        run_fixture(OWNER, directory, progress=progress)
    assert progress.stage == stage
    assert (directory / MARKER).read_text() == OWNER + "\n"
    if stage == ProbeStage.NAMESPACE_REFERENCE:
        spawn.assert_not_called()
    else:
        spawn.assert_called_once()
    own.assert_not_called()
    scope.return_value.attach.assert_not_called()


def test_supervisor_init_failure_reaps_only_through_pinned_owner(tmp_path: Path) -> None:
    directory = private_dir(tmp_path)
    process = Mock(spec=subprocess.Popen)
    process.stdin = Mock()
    process.stdout = Mock()
    child = Mock(spec=OwnedChild)
    child.reap_if_exited.return_value = True
    progress = ProbeProgress()
    with (
        patch("taklebox.providers.worker_probe._check_storage"),
        patch("taklebox.providers.worker_probe.require_owner_runtime"),
        patch("taklebox.providers.worker_probe.ExclusiveScope") as scope,
        patch("taklebox.providers.worker_probe.fixture_argv", return_value=("/usr/bin/bwrap",)),
        patch("taklebox.providers.worker_probe.subprocess.Popen", return_value=process),
        patch("taklebox.providers.worker_probe.OwnedChild", return_value=child),
        patch("taklebox.providers.worker_probe.CleanupSupervisor", side_effect=ValueError()),
        pytest.raises(ValueError),
    ):
        run_fixture(OWNER, directory, progress=progress)
    assert progress.stage == ProbeStage.SUPERVISOR_INIT
    assert (directory / MARKER).read_text() == OWNER + "\n"
    process.stdin.write.assert_not_called()
    process.poll.assert_not_called()
    child.reap_if_exited.assert_called_once()
    child.close.assert_called_once()
    scope.return_value.attach.assert_not_called()


def test_unreleased_cleanup_does_not_wait_past_original_deadline() -> None:
    process = Mock(spec=subprocess.Popen)
    process.stdin = Mock()
    process.stdout = Mock()
    process.poll.return_value = None
    with (
        patch("taklebox.providers.worker_probe.time.monotonic_ns", side_effect=[1, 100]),
        patch("taklebox.providers.worker_probe.time.clock_gettime_ns", return_value=1),
        patch("taklebox.providers.worker_probe.time.sleep") as sleep,
    ):
        _abort_unreleased(process, None, 100, 100)
    process.poll.assert_called_once()
    sleep.assert_called_once()
    process.kill.assert_not_called()
    process.terminate.assert_not_called()
