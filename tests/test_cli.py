"""Package and CLI smoke tests; no external services."""

import json
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory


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
