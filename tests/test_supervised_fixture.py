"""Configuration-driven offline supervision; no service or real model."""

import asyncio
import json
import os
import subprocess
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest

from taklebox.config import ConfigError, load_config
from taklebox.core.approval import OperatorDecision
from taklebox.core.policy import ActionEffect, EffectiveAction
from taklebox.core.state import StateScope
from taklebox.operator_review import review_fixture_action
from taklebox.replay import replay_export
from taklebox.sqlite_state import SQLiteStateStore
from taklebox.supervised_fixture import DESTINATION, run_supervised_fixture


def test_supervised_approved_and_refused_fixtures() -> None:
    async def run() -> None:
        config = load_config(Path("examples/agent.yaml"))
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for decision in (OperatorDecision.APPROVE, OperatorDecision.DENY):
                reviewed: list[EffectiveAction] = []

                async def approve(
                    action: EffectiveAction,
                    *,
                    reviewed: list[EffectiveAction] = reviewed,
                    decision: OperatorDecision = decision,
                ) -> OperatorDecision:
                    reviewed.append(action)

                    async def exchange(display: bytes) -> bytes:
                        assert b"SYNTHETIC ACTION REVIEW" in display
                        assert b'"query": "sample"' in display
                        assert action.digest().encode("ascii") in display
                        return f"{decision.value} {action.digest()}\n".encode("ascii")

                    return await review_fixture_action(action, exchange=exchange)

                path = root / decision.value
                report = await run_supervised_fixture(
                    config, "fixture", path, confirm_synthetic=True, approve=approve
                )
                expected = int(decision == OperatorDecision.APPROVE)
                assert report["fixture_calls"] == expected
                assert report["dispatch_attempts"] == expected
                assert report["replay_verified"] is True
                assert report["live_execution_enabled"] is False
                assert len(reviewed) == 1
                assert reviewed[0].effect == ActionEffect.READ_ONLY
                run_id = report["run_id"]
                assert isinstance(run_id, str)
                with closing(SQLiteStateStore(path / "ledger.sqlite3", read_only=True)) as store:
                    scope = StateScope("fixture", "fixture", DESTINATION)
                    audit = replay_export(store.export_ledger_run(scope, run_id))
                    assert json.loads(audit.report)["observed_local_invocations"] == expected
                assert (path.stat().st_mode & 0o777) == 0o700
                assert ((path / "ledger.sqlite3").stat().st_mode & 0o777) == 0o600

    asyncio.run(run())


def test_supervised_config_and_authority_refusals() -> None:
    async def run() -> None:
        config = load_config(Path("examples/agent.yaml"))
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for index, invalid in enumerate(
                (
                    replace(config, inference=replace(config.inference, model="not-fixture")),
                    replace(config, inference=replace(config.inference, allow_remote=True)),
                    replace(config, mcp_servers=()),
                    replace(config, grants=(replace(config.grants[0], allow=("other",)),)),
                )
            ):
                path = root / str(index)
                with pytest.raises(ConfigError):
                    await run_supervised_fixture(invalid, "fixture", path, confirm_synthetic=True)
                assert not path.exists()
            with pytest.raises(ConfigError):
                await run_supervised_fixture(
                    config, "fixture", root / "unauthorized", confirm_synthetic=False
                )
            assert not (root / "unauthorized").exists()

            reviews: list[EffectiveAction] = []

            async def unexpected(action: EffectiveAction) -> OperatorDecision:
                reviews.append(action)
                return OperatorDecision.DENY

            denied = replace(config, grants=(replace(config.grants[0], allow=()),))
            path = root / "denied"
            report = await run_supervised_fixture(
                denied, "fixture", path, confirm_synthetic=True, approve=unexpected
            )
            assert report["stop"] == "denied"
            assert report["fixture_calls"] == 0
            assert report["replay_verified"] is True
            assert reviews == []
            before = (path / "ledger.sqlite3").read_bytes()
            with pytest.raises(FileExistsError):
                await run_supervised_fixture(config, "fixture", path, confirm_synthetic=True)
            assert (path / "ledger.sqlite3").read_bytes() == before

    asyncio.run(run())


def test_review_refuses_stale_malformed_and_expired_responses() -> None:
    async def run() -> None:
        config = load_config(Path("examples/agent.yaml"))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "fixture"

            decisions: list[OperatorDecision] = []

            async def approve(action: EffectiveAction) -> OperatorDecision:
                for answer in (b"", b"approve\n", b"approve " + b"0" * 64 + b"\n"):

                    async def exchange(display: bytes, answer: bytes = answer) -> bytes:
                        return answer

                    decisions.append(await review_fixture_action(action, exchange=exchange))

                async def slow(display: bytes) -> bytes:
                    await asyncio.sleep(1)
                    return f"approve {action.digest()}\n".encode("ascii")

                with patch("taklebox.operator_review.REVIEW_SECONDS", 0.001):
                    decisions.append(await review_fixture_action(action, exchange=slow))
                return OperatorDecision.DENY

            report = await run_supervised_fixture(
                config, "fixture", path, confirm_synthetic=True, approve=approve
            )
            assert report["fixture_calls"] == 0
            assert report["stop"] == "denied"
            assert decisions == [OperatorDecision.DENY] * 4

    asyncio.run(run())


def test_supervised_cli_without_terminal_denies() -> None:
    with TemporaryDirectory() as directory:
        path = Path(directory) / "fixture"
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "taklebox",
                "supervise-fixture",
                "examples/agent.yaml",
                "--server",
                "fixture",
                "--state-dir",
                str(path),
                "--confirm-synthetic",
            ],
            input="approve\n",
            capture_output=True,
            text=True,
            timeout=5,
            start_new_session=True,
            check=False,
        )
        assert result.returncode == 1
        assert not result.stderr
        report = json.loads(result.stdout)
        assert report["mode"] == "offline_supervised_fixture"
        assert report["stop"] == "denied"
        assert report["fixture_calls"] == 0
        assert report["live_execution_enabled"] is False
        assert os.path.isfile(path / "ledger.sqlite3")
