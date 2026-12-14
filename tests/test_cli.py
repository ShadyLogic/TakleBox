"""Package and CLI smoke tests; no external services."""

import subprocess
import sys
from importlib.metadata import version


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
    assert "unrecognized arguments" in result.stderr
