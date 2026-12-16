"""Package and CLI smoke tests; no external services."""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from taklebox._export_codec import encode_export
from taklebox.core.ledger import MAX_EXPORT_BYTES, EventKind, EventReason, LedgerEvent
from taklebox.core.run_evidence import RunEvidence
from taklebox.core.state import StateScope, StateSnapshot
from taklebox.replay import replay_export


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
