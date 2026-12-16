"""Package and CLI smoke tests; no external services."""

import json
import os
import sqlite3
import stat
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from taklebox._export_codec import encode_export
from taklebox.core.ledger import MAX_EXPORT_BYTES, EventKind, EventReason, LedgerEvent
from taklebox.core.run_evidence import RunEvidence
from taklebox.core.state import StateError, StateScope, StateSnapshot
from taklebox.replay import replay_export
from taklebox.sqlite_state import _SCHEMA_V1, _SCHEMA_V2, MAX_INSPECTION_BYTES, SQLiteStateStore


def invoke(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "taklebox", *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=5,
    )


def test_version() -> None:
    result = invoke("--version")
    assert result.returncode == 0
    assert result.stdout.strip() == f"taklebox {version('taklebox')}"
    assert not result.stderr


def test_help() -> None:
    for args in ((), ("--help",)):
        result = invoke(*args)
        assert result.returncode == 0
        assert "usage: taklebox" in result.stdout
        assert not result.stderr


def test_unimplemented_action_fails_closed() -> None:
    result = invoke("run", "agent.yaml")
    assert result.returncode == 2
    assert "invalid choice" in result.stderr


def test_validate_and_invalid_config() -> None:
    result = invoke("validate", "examples/agent.yaml")
    assert result.returncode == 0
    assert not result.stderr
    assert json.loads(result.stdout) == {
        "valid": True,
        "version": 1,
        "server_count": 1,
        "grant_count": 1,
        "execution_enabled": False,
    }
    with TemporaryDirectory() as directory:
        path = Path(directory) / "invalid.yaml"
        path.write_text("version: synthetic-secret-canary", encoding="utf-8")
        result = invoke("validate", str(path))
        assert result.returncode == 1
        assert not result.stdout
        assert "synthetic-secret-canary" not in result.stderr


def test_discovery_requires_explicit_known_local_server() -> None:
    result = invoke("discover", "examples/agent.yaml")
    assert result.returncode == 2
    result = invoke("discover", "examples/agent.yaml", "--server", "unknown")
    assert result.returncode == 1
    assert not result.stdout
    with TemporaryDirectory() as directory:
        path = Path(directory) / "remote.yaml"
        source = Path("examples/agent.yaml").read_text(encoding="utf-8")
        source = source.replace(
            "url: http://127.0.0.1:8000/mcp",
            "url: https://example.invalid/mcp\n    allow_remote: true",
        )
        path.write_text(source, encoding="utf-8")
        result = invoke("validate", str(path))
        assert result.returncode == 0
        result = invoke("discover", str(path), "--server", "fixture")
        assert result.returncode == 1
        assert not result.stdout
        assert "example.invalid" not in result.stderr


def test_offline_demo() -> None:
    result = invoke("demo")
    assert result.returncode == 0
    assert not result.stderr
    report = json.loads(result.stdout)
    assert report["mode"] == "offline_synthetic"
    assert report["stop"] == "complete"
    assert report["fixture_calls"] == report["dispatch_attempts"] == 1
    assert report["outcomes"] == [
        {"status": "SUCCESS", "evidence": "PROTOCOL", "state_changed": None}
    ]
    assert report["live_execution_enabled"] is False
    assert report["unverified_model_text"] == "Synthetic record received."


def _export(*, stopped: bool = True) -> str:
    scope = StateScope("synthetic-private-agent", "synthetic-server", "synthetic-destination")
    run_id = "synthetic-private-run"
    observed = datetime(2026, 12, 15, tzinfo=UTC)
    events: tuple[LedgerEvent, ...] = (
        LedgerEvent(scope, run_id, 1, observed, EventKind.RUN_STARTED),
    )
    if stopped:
        events += (
            LedgerEvent(
                scope,
                run_id,
                2,
                observed,
                EventKind.RUN_STOPPED,
                reason=EventReason.COMPLETE,
            ),
        )
    return encode_export(RunEvidence(run_id, StateSnapshot(scope), events, ()))


def test_offline_replay_cli() -> None:
    with TemporaryDirectory() as directory:
        path = Path(directory) / "run.json"
        for stopped in (True, False):
            encoded = _export(stopped=stopped)
            path.write_bytes(encoded.encode("ascii"))
            result = invoke("replay", str(path))
            assert result.returncode == 0
            assert not result.stderr
            assert result.stdout == replay_export(encoded).report + "\n"
            report = json.loads(result.stdout)
            assert report["coverage"] == ("stopped" if stopped else "incomplete_prefix")
            assert report["dispatch_intents"] == 0
            assert report["current_state_equality"] == "not_established_by_offline_replay"
            assert "synthetic-private-agent" not in result.stdout
            assert "synthetic-private-run" not in result.stdout
            assert path.read_bytes() == encoded.encode("ascii")


def test_replay_rejects_invalid_files_without_disclosure() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        path = root / "synthetic-private-path"
        encoded = _export().encode("ascii")
        for data in (
            b"",
            b"synthetic-private-content",
            b"\xff",
            encoded + b"\n",
            encoded.replace(b"synthetic-private-run", b"synthetic-other-run"),
        ):
            path.write_bytes(data)
            result = invoke("replay", str(path))
            assert result.returncode == 1
            assert not result.stdout
            assert result.stderr == "taklebox: operation failed\n"
            assert path.read_bytes() == data
        with path.open("wb") as target:
            target.truncate(MAX_EXPORT_BYTES + 1)
        result = invoke("replay", str(path))
        assert result.returncode == 1
        assert not result.stdout
        assert result.stderr == "taklebox: operation failed\n"
        assert path.stat().st_size == MAX_EXPORT_BYTES + 1


def test_replay_rejects_nonregular_inputs() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        target = root / "run.json"
        target.write_text(_export(), encoding="ascii")
        link = root / "link"
        link.symlink_to(target)
        fifo = root / "fifo"
        os.mkfifo(fifo)
        for path in (root, root / "missing", link, fifo):
            result = invoke("replay", str(path))
            assert result.returncode == 1
            assert not result.stdout
            assert result.stderr == "taklebox: operation failed\n"
        assert target.read_text(encoding="ascii") == _export()


def _ledger_args(path: Path, operation: str) -> tuple[str, ...]:
    return (
        "ledger",
        operation,
        str(path),
        "--agent",
        "synthetic-private-agent",
        "--server",
        "synthetic-server",
        "--destination",
        "synthetic-destination",
        "--run-id",
        "synthetic-private-run",
    )


def _ledger_database(path: Path, *, stopped: bool = True) -> str:
    scope = StateScope("synthetic-private-agent", "synthetic-server", "synthetic-destination")
    run_id = "synthetic-private-run"
    observed = datetime(2026, 12, 15, tzinfo=UTC)
    with closing(SQLiteStateStore(path)) as store:
        store.start_ledger_run(LedgerEvent(scope, run_id, 1, observed, EventKind.RUN_STARTED))
        if stopped:
            store.append_ledger_events(
                scope,
                run_id,
                (
                    LedgerEvent(
                        scope,
                        run_id,
                        2,
                        observed,
                        EventKind.RUN_STOPPED,
                        reason=EventReason.COMPLETE,
                    ),
                ),
            )
        return store.export_ledger_run(scope, run_id)


def test_ledger_inspect_export_and_replay() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        for stopped in (True, False):
            path = root / f"state-{stopped}.sqlite3"
            output = root / f"export-{stopped}.json"
            encoded = _ledger_database(path, stopped=stopped)
            before = path.read_bytes()
            result = invoke(*_ledger_args(path, "inspect"))
            assert result.returncode == 0
            assert not result.stderr
            assert result.stdout == replay_export(encoded).report + "\n"
            assert "synthetic-private-agent" not in result.stdout
            assert "synthetic-private-run" not in result.stdout
            args = (*_ledger_args(path, "export"), "--output", str(output))
            result = invoke(*args)
            assert result.returncode == 0
            assert not result.stderr
            assert json.loads(result.stdout) == {"exported": True, "format_version": 1}
            assert output.read_bytes() == encoded.encode("ascii")
            assert stat.S_IMODE(output.stat().st_mode) == 0o600
            assert invoke("replay", str(output)).stdout == replay_export(encoded).report + "\n"
            result = invoke(*args)
            assert result.returncode == 1
            assert not result.stdout
            assert output.read_bytes() == encoded.encode("ascii")
            assert path.read_bytes() == before
            assert not list(root.glob(f"{path.name}-*"))


def test_ledger_inspection_refuses_wrong_scope_and_sidecars() -> None:
    with TemporaryDirectory() as directory:
        path = Path(directory) / "state.sqlite3"
        _ledger_database(path)
        before = path.read_bytes()
        args = _ledger_args(path, "inspect")
        result = invoke(*args[:-1], "wrong-run")
        assert result.returncode == 1
        assert not result.stdout
        assert result.stderr == "taklebox: operation failed\n"
        wrong_scope = list(args)
        wrong_scope[wrong_scope.index("--server") + 1] = "wrong-server"
        result = invoke(*wrong_scope)
        assert result.returncode == 1
        assert not result.stdout
        assert result.stderr == "taklebox: operation failed\n"
        for suffix in ("-journal", "-wal", "-shm"):
            sidecar = Path(str(path) + suffix)
            sidecar.write_bytes(b"synthetic")
            result = invoke(*args)
            assert result.returncode == 1
            assert not result.stdout
            assert sidecar.read_bytes() == b"synthetic"
            sidecar.unlink()
        assert path.read_bytes() == before


def test_ledger_inspection_never_creates_or_migrates() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        missing = root / "missing.sqlite3"
        legacy = root / "legacy.sqlite3"
        legacy_v2 = root / "legacy-v2.sqlite3"
        for path, schema, version in ((legacy, _SCHEMA_V1, 1), (legacy_v2, _SCHEMA_V2, 2)):
            with closing(sqlite3.connect(path)) as db, db:
                for statement in schema.values():
                    db.execute(statement)
                db.execute(f"PRAGMA user_version = {version}")
        before = legacy.read_bytes()
        before_v2 = legacy_v2.read_bytes()
        link = root / "link"
        link.symlink_to(legacy)
        wal = root / "wal.sqlite3"
        _ledger_database(wal)
        with closing(sqlite3.connect(wal)) as db:
            assert db.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)
        wal_before = wal.read_bytes()
        malformed = root / "malformed.sqlite3"
        malformed.write_bytes(b"synthetic" * 100)
        fifo = root / "fifo"
        os.mkfifo(fifo)
        oversized = root / "oversized"
        with oversized.open("wb") as target:
            target.truncate(MAX_INSPECTION_BYTES + 1)
        output = root / "export.json"
        for path in (missing, legacy, legacy_v2, link, fifo, root, oversized, wal, malformed):
            result = invoke(*_ledger_args(path, "export"), "--output", str(output))
            assert result.returncode == 1
            assert not result.stdout
            assert result.stderr == "taklebox: operation failed\n"
            assert not output.exists()
        assert not missing.exists()
        assert legacy.read_bytes() == before
        assert legacy_v2.read_bytes() == before_v2
        assert wal.read_bytes() == wal_before
        assert not list(root.glob(f"{wal.name}-*"))


def test_ledger_inspection_refuses_writes() -> None:
    with TemporaryDirectory() as directory:
        path = Path(directory) / "state.sqlite3"
        _ledger_database(path)
        before = path.read_bytes()
        scope = StateScope("agent", "server", "destination")
        event = LedgerEvent(
            scope, "new-run", 1, datetime(2026, 12, 15, tzinfo=UTC), EventKind.RUN_STARTED
        )
        with closing(SQLiteStateStore(path, read_only=True)) as store:
            try:
                store.start_ledger_run(event)
            except StateError:
                pass
            else:
                raise AssertionError("inspection store accepted write")
        assert path.read_bytes() == before


def _recovery_args(path: Path, backup: Path) -> tuple[str, ...]:
    return (
        *_ledger_args(path, "recover")[:-2],
        "--backup-dir",
        str(backup),
        "--confirm-exclusive",
        "--apply",
    )


def test_ledger_recover_clean_scope_and_explicit_authorization() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        path = root / "state.sqlite3"
        _ledger_database(path)
        before = path.read_bytes()
        backup = root / "backup"
        args = _recovery_args(path, backup)
        for incomplete in (args[:-1], (*args[:-2], args[-1])):
            result = invoke(*incomplete)
            assert result.returncode == 2
            assert not backup.exists()
            assert path.read_bytes() == before
        result = invoke(*args)
        assert result.returncode == 0
        assert not result.stderr
        assert json.loads(result.stdout) == {
            "backup_verified": True,
            "newly_recovered_unknown": 0,
            "unresolved": 0,
            "scope_blocked": False,
            "execution_enabled": False,
        }
        assert stat.S_IMODE(backup.stat().st_mode) == 0o700
        for name in ("backup.sqlite3", "manifest.json"):
            assert stat.S_IMODE((backup / name).stat().st_mode) == 0o600
        assert path.read_bytes() == before
        result = invoke(*args)
        assert result.returncode == 1
        assert result.stderr == "taklebox: operation failed\n"
        assert not result.stdout
        assert path.read_bytes() == before


def test_ledger_recovery_refuses_unsafe_sources_and_wrong_scope() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        path = root / "state.sqlite3"
        _ledger_database(path)
        before = path.read_bytes()
        backup = root / "backup"
        missing = root / "missing"
        malformed = root / "malformed"
        malformed.write_bytes(b"synthetic" * 100)
        link = root / "link"
        link.symlink_to(path)
        fifo = root / "fifo"
        os.mkfifo(fifo)
        oversized = root / "oversized"
        with oversized.open("wb") as target:
            target.truncate(MAX_INSPECTION_BYTES + 1)
        legacy = root / "legacy.sqlite3"
        legacy_v2 = root / "legacy-v2.sqlite3"
        for source, schema, version in ((legacy, _SCHEMA_V1, 1), (legacy_v2, _SCHEMA_V2, 2)):
            with closing(sqlite3.connect(source)) as db, db:
                for statement in schema.values():
                    db.execute(statement)
                db.execute(f"PRAGMA user_version = {version}")
        wal = root / "wal.sqlite3"
        _ledger_database(wal)
        with closing(sqlite3.connect(wal)) as db:
            assert db.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)
        originals = {source: source.read_bytes() for source in (legacy, legacy_v2, wal, malformed)}
        for source in (missing, malformed, link, fifo, oversized, legacy, legacy_v2, wal, root):
            result = invoke(*_recovery_args(source, backup))
            assert result.returncode == 1
            assert not result.stdout
            assert result.stderr == "taklebox: operation failed\n"
            assert not backup.exists()
        assert not missing.exists()
        alias = root / "alias"
        os.link(path, alias)
        result = invoke(*_recovery_args(path, backup))
        assert result.returncode == 1
        assert not backup.exists()
        assert alias.read_bytes() == before
        alias.unlink()
        for source, original in originals.items():
            assert source.read_bytes() == original
        for suffix in ("-journal", "-wal", "-shm"):
            sidecar = Path(str(path) + suffix)
            sidecar.write_bytes(b"synthetic")
            result = invoke(*_recovery_args(path, backup))
            assert result.returncode == 1
            assert not backup.exists()
            assert sidecar.read_bytes() == b"synthetic"
            sidecar.unlink()
            result = invoke(*_recovery_args(path, sidecar))
            assert result.returncode == 1
            assert not sidecar.exists()
        wrong = tuple(
            "wrong" if value == "synthetic-private-agent" else value
            for value in _recovery_args(path, backup)
        )
        result = invoke(*wrong)
        assert result.returncode == 1
        assert not result.stdout
        assert result.stderr == "taklebox: operation failed\n"
        assert path.read_bytes() == before


def test_ledger_reconcile_refuses_invalid_review_files() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        path = root / "state.sqlite3"
        _ledger_database(path)
        original = path.read_bytes()
        backup = root / "backup"
        review = root / "review"
        review.touch(mode=0o600)
        review.write_bytes(b"synthetic-private-content")
        link = root / "link"
        link.symlink_to(review)
        fifo = root / "fifo"
        os.mkfifo(fifo)
        oversized = root / "oversized"
        oversized.touch(mode=0o600)
        with oversized.open("wb") as stream:
            stream.truncate(64 * 1024 + 1)
        args = (
            "ledger",
            "reconcile",
            *_recovery_args(path, backup)[2:],
            "--confirm-reviewed",
            "--review",
        )
        for source in (review, link, fifo, oversized, root, root / "missing"):
            result = invoke(*args, str(source))
            assert result.returncode == 1
            assert not result.stdout
            assert result.stderr == "taklebox: operation failed\n"
            assert not backup.exists()
            assert path.read_bytes() == original
        review.chmod(0o644)
        result = invoke(*args, str(review))
        assert result.returncode == 1
        assert not backup.exists()
        assert path.read_bytes() == original
