"""Local temporary SQLite contract and transaction failure tests."""

import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from taklebox._state_codec import encode_intent
from taklebox.backup import BackupManifest, backup_database, restore_database
from taklebox.core.contracts import (
    EvidenceLevel,
    ExecutionOutcome,
    ExecutionStatus,
    JsonObject,
    OperationContext,
    ToolRef,
)
from taklebox.core.credentials import SecretRef, SecretScope
from taklebox.core.policy import ActionEffect, ActionScope, EffectiveAction
from taklebox.core.state import (
    DispatchIntent,
    Fact,
    ReconciliationRecord,
    StateDelta,
    StateError,
    StateScope,
    StateSnapshot,
    StateStore,
    TerminalRecord,
)
from taklebox.sqlite_state import _SCHEMA_V1, SQLITE_SCHEMA_VERSION, SQLiteStateStore

SCOPE = StateScope("agent", "alpha", "target")
REF = ToolRef("alpha", "capture", "a" * 64)
REFERENCE = SecretRef(
    "fixture-ref", SecretScope("agent", ToolRef("alpha", "use", "b" * 64), "target", "managed"), 1
)
NOW = datetime(2026, 12, 15, tzinfo=UTC)
DELTA = StateDelta((Fact("ready", True), Fact("count", 2)), (REFERENCE,))


def _intent(
    snapshot: StateSnapshot, action_id: str = "action", call_id: str = "call"
) -> DispatchIntent:
    scope = ActionScope(
        "actor",
        snapshot.scope.agent_id,
        "run",
        "c" * 64,
        "cfg",
        "pol",
        "integration",
        str(snapshot.version),
    )
    ref = replace(REF, server_id=snapshot.scope.server_id)
    action = EffectiveAction(
        scope,
        "d" * 64,
        action_id,
        call_id,
        ref,
        snapshot.scope.destination,
        JsonObject(),
        ActionEffect.READ_ONLY,
    )
    return DispatchIntent.from_action(action, snapshot, OperationContext("run", call_id, 100), NOW)


def _success(intent: DispatchIntent) -> TerminalRecord:
    outcome = ExecutionOutcome(
        intent.context, ExecutionStatus.SUCCESS, EvidenceLevel.APPLICATION, True
    )
    return TerminalRecord(intent.key, outcome, NOW + timedelta(seconds=1))


class SQLiteStateTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "state.sqlite3"
        self.store = SQLiteStateStore(self.path)
        self.addCleanup(self.store.close)

    def test_durable_intent_then_atomic_terminal_and_state(self) -> None:
        port: StateStore = self.store
        initial = port.load(SCOPE)
        intent = _intent(initial)
        port.begin(intent)
        self.assertEqual(port.unresolved(SCOPE), (intent,))
        self.assertIsNone(self.store.read_terminal(intent.key))
        self.store.close()
        with closing(SQLiteStateStore(self.path)) as reopened:
            self.assertEqual(reopened.load(SCOPE), initial)
            self.assertEqual(reopened.unresolved(SCOPE), (intent,))
            terminal = _success(intent)
            updated = reopened.commit(intent, terminal, DELTA)
            self.assertEqual(updated.version, 1)
            self.assertTrue(updated.contains_references((REFERENCE,)))
            self.assertEqual(updated.facts[0].source, intent.key)
            self.assertEqual(reopened.read_terminal(intent.key), terminal)
            self.assertEqual(reopened.unresolved(SCOPE), ())
        with closing(SQLiteStateStore(self.path)) as reopened:
            self.assertEqual(reopened.load(SCOPE), updated)
            self.assertEqual(reopened.read_terminal(intent.key), terminal)
            with self.assertRaises(StateError):
                reopened.commit(intent, terminal, DELTA)

    def test_duplicates_stale_and_unresolved_scopes(self) -> None:
        initial = self.store.load(SCOPE)
        intent = _intent(initial)
        self.store.begin(intent)
        for blocked in (intent, _intent(initial, "second", "second")):
            with self.subTest(blocked=blocked), self.assertRaises(StateError):
                self.store.begin(blocked)
        other_scope = replace(SCOPE, agent_id="other")
        other = self.store.load(other_scope)
        with self.assertRaises(StateError):
            self.store.begin(_intent(other, "other", "call"))
        other_intent = _intent(other, "other", "other")
        self.store.begin(other_intent)
        self.assertEqual(self.store.unresolved(other_scope), (other_intent,))
        updated = self.store.commit(intent, _success(intent), DELTA)
        with self.assertRaises(StateError):
            self.store.begin(_intent(initial, "stale", "stale"))
        for duplicate in (
            _intent(updated, "action", "new"),
            _intent(updated, "new", "call"),
        ):
            with self.subTest(duplicate=duplicate), self.assertRaises(StateError):
                self.store.begin(duplicate)
        next_intent = _intent(updated, "next", "next")
        self.store.begin(next_intent)
        self.assertEqual(self.store.unresolved(SCOPE), (next_intent,))

    def test_unknown_blocks_after_reopen_and_never_advances_state(self) -> None:
        initial = self.store.load(SCOPE)
        intent = _intent(initial)
        self.store.begin(intent)
        outcome = ExecutionOutcome(
            intent.context, ExecutionStatus.UNKNOWN, EvidenceLevel.NONE, None
        )
        terminal = TerminalRecord(intent.key, outcome, NOW)
        with self.assertRaises(StateError):
            self.store.commit(intent, terminal, DELTA)
        self.assertEqual(self.store.commit(intent, terminal, StateDelta()), initial)
        self.store.close()
        with closing(SQLiteStateStore(self.path)) as reopened:
            self.assertEqual(reopened.read_terminal(intent.key), terminal)
            self.assertEqual(reopened.unresolved(SCOPE), (intent,))
            self.assertEqual(reopened.load(SCOPE), initial)
            with self.assertRaises(StateError):
                reopened.begin(_intent(initial, "second", "second"))

    def test_atomic_rollback_on_database_write_failure(self) -> None:
        initial = self.store.load(SCOPE)
        intent = _intent(initial)
        self.store.begin(intent)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TRIGGER fixture_abort BEFORE UPDATE ON state_snapshots "
                "BEGIN SELECT RAISE(ABORT, 'fixture'); END"
            )
        with self.assertRaises(StateError):
            self.store.commit(intent, _success(intent), DELTA)
        self.assertEqual(self.store.load(SCOPE), initial)
        self.assertIsNone(self.store.read_terminal(intent.key))
        self.assertEqual(self.store.unresolved(SCOPE), (intent,))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TRIGGER fixture_abort")
        self.store.close()
        with closing(SQLiteStateStore(self.path)) as reopened:
            self.assertEqual(reopened.load(SCOPE), initial)
            self.assertIsNone(reopened.read_terminal(intent.key))
            self.assertEqual(reopened.unresolved(SCOPE), (intent,))

    def test_unavailable_and_unsupported_database_fail_closed(self) -> None:
        intent = _intent(self.store.load(SCOPE))
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("BEGIN IMMEDIATE")
            with self.assertRaises(StateError):
                self.store.begin(intent)
            db.rollback()
        self.assertEqual(self.store.unresolved(SCOPE), ())
        self.store.close()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA user_version = 4")
        with self.assertRaises(StateError):
            SQLiteStateStore(self.path)
        invalid = self.path.with_name("invalid.sqlite3")
        invalid.write_bytes(b"not a database")
        with self.assertRaises(StateError):
            SQLiteStateStore(invalid)

    def test_malformed_snapshot_and_intent_fail_closed(self) -> None:
        intent = _intent(self.store.load(SCOPE))
        self.store.begin(intent)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE state_snapshots SET payload = ?", ("[]",))
            db.execute("UPDATE action_records SET intent = ?", ("[]",))
        with self.assertRaises(StateError):
            self.store.load(SCOPE)
        with self.assertRaises(StateError):
            self.store.unresolved(SCOPE)
        with self.assertRaises(StateError):
            self.store.commit(intent, _success(intent), DELTA)

    def test_recovery_preserves_original_intent_and_unknown_terminal(self) -> None:
        initial = self.store.load(SCOPE)
        intent = _intent(initial)
        self.store.begin(intent)
        other_scope = replace(SCOPE, agent_id="other")
        other_intent = _intent(self.store.load(other_scope), "other", "other")
        self.store.begin(other_intent)
        self.store.close()
        with closing(SQLiteStateStore(self.path)) as reopened:
            observed = NOW + timedelta(seconds=1)
            self.assertEqual(reopened.recover(SCOPE, observed), (intent,))
            terminal = reopened.read_terminal(intent.key)
            assert terminal is not None
            self.assertEqual(terminal.outcome.status, ExecutionStatus.UNKNOWN)
            self.assertEqual(terminal.outcome.evidence, EvidenceLevel.NONE)
            self.assertEqual(terminal.outcome.context, intent.context)
            self.assertEqual(terminal.observed_at, observed)
            self.assertEqual(reopened.load(SCOPE), initial)
            self.assertIsNone(reopened.read_terminal(other_intent.key))
            self.assertEqual(reopened.unresolved(SCOPE), (intent,))
            with self.assertRaises(StateError):
                reopened.commit(intent, _success(intent), DELTA)
            with self.assertRaises(StateError):
                reopened.begin(_intent(initial, "next", "next"))
        with closing(SQLiteStateStore(self.path)) as reopened:
            self.assertEqual(reopened.recover(SCOPE, NOW + timedelta(seconds=2)), (intent,))
            self.assertEqual(reopened.read_terminal(intent.key), terminal)
            self.assertEqual(reopened.load(SCOPE), initial)

    def test_recovery_conflict_rolls_back_and_remains_blocked(self) -> None:
        initial = self.store.load(SCOPE)
        intent = _intent(initial)
        self.store.begin(intent)
        with self.assertRaises(StateError):
            self.store.recover(SCOPE, NOW - timedelta(seconds=1))
        self.assertIsNone(self.store.read_terminal(intent.key))
        self.assertEqual(self.store.unresolved(SCOPE), (intent,))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TRIGGER recover_abort BEFORE UPDATE ON action_records "
                "BEGIN SELECT RAISE(ABORT, 'fixture'); END"
            )
        with self.assertRaises(StateError):
            self.store.recover(SCOPE, NOW + timedelta(seconds=1))
        self.assertIsNone(self.store.read_terminal(intent.key))
        self.assertEqual(self.store.load(SCOPE), initial)
        self.assertEqual(self.store.unresolved(SCOPE), (intent,))

    def test_abrupt_process_exit_at_three_dispatch_boundaries(self) -> None:
        # Child uses only synthetic intent, local marker and SQLite; no external send.
        script = """
import os
import sys
from datetime import timedelta
from pathlib import Path

from taklebox._state_codec import decode_intent
from taklebox.core.contracts import EvidenceLevel, ExecutionOutcome, ExecutionStatus
from taklebox.core.state import StateDelta, TerminalRecord
from taklebox.sqlite_state import SQLiteStateStore

path, encoded, phase, marker = sys.argv[1:]
store = SQLiteStateStore(Path(path))
intent = decode_intent(encoded)
store.begin(intent)
if phase != "before_send":
    Path(marker).write_text("synthetic send", encoding="utf-8")
if phase == "after_commit":
    outcome = ExecutionOutcome(
        intent.context, ExecutionStatus.SUCCESS, EvidenceLevel.PROTOCOL, None
    )
    terminal = TerminalRecord(intent.key, outcome, intent.created_at + timedelta(seconds=1))
    store.commit(intent, terminal, StateDelta())
os._exit(0)
"""
        for phase in ("before_send", "after_send", "after_commit"):
            with self.subTest(phase=phase):
                path = self.path.with_name(f"{phase}.sqlite3")
                marker = path.with_suffix(".marker")
                initial = StateSnapshot(SCOPE)
                intent = _intent(initial)
                args = [
                    sys.executable,
                    "-c",
                    script,
                    str(path),
                    encode_intent(intent),
                    phase,
                    str(marker),
                ]
                subprocess.run(args, check=True, timeout=10, capture_output=True)
                self.assertEqual(marker.exists(), phase != "before_send")
                with closing(SQLiteStateStore(path)) as reopened:
                    observed = NOW + timedelta(seconds=2)
                    blocked = reopened.recover(SCOPE, observed)
                    terminal = reopened.read_terminal(intent.key)
                    assert terminal is not None
                    if phase == "after_commit":
                        self.assertEqual(blocked, ())
                        self.assertEqual(terminal.outcome.status, ExecutionStatus.SUCCESS)
                    else:
                        self.assertEqual(blocked, (intent,))
                        self.assertEqual(terminal.outcome.status, ExecutionStatus.UNKNOWN)
                        self.assertEqual(terminal.outcome.evidence, EvidenceLevel.NONE)
                    self.assertEqual(reopened.load(SCOPE), initial)

    def _review(self, intent: DispatchIntent) -> ReconciliationRecord:
        observed = NOW + timedelta(seconds=2)
        outcome = ExecutionOutcome(
            intent.context, ExecutionStatus.SUCCESS, EvidenceLevel.APPLICATION, True
        )
        return ReconciliationRecord(
            intent.scope,
            intent.action_digest,
            intent.expected_version,
            "recorded-observation",
            "fixture-reviewer",
            observed + timedelta(seconds=1),
            TerminalRecord(intent.key, outcome, observed),
            StateDelta((Fact("ready", True),)),
        )

    def _unknown(self, intent: DispatchIntent) -> TerminalRecord:
        self.store.begin(intent)
        self.store.recover(intent.scope, NOW + timedelta(seconds=1))
        terminal = self.store.read_terminal(intent.key)
        assert terminal is not None
        return terminal

    def test_reviewed_reconciliation_preserves_unknown_and_reopens_scope(self) -> None:
        initial = self.store.load(SCOPE)
        intent = _intent(initial)
        unknown = self._unknown(intent)
        record = self._review(intent)
        updated = self.store.reconcile(record)
        self.assertEqual(updated.version, 1)
        self.assertEqual(updated.facts[0].fact, Fact("ready", True))
        self.assertEqual(updated.facts[0].source, intent.key)
        self.assertEqual(self.store.read_terminal(intent.key), unknown)
        self.assertEqual(self.store.read_reconciliation(intent.key), record)
        self.assertEqual(self.store.unresolved(SCOPE), ())
        with self.assertRaises(StateError):
            self.store.reconcile(record)
        with self.assertRaises(StateError):
            self.store.commit(intent, _success(intent), DELTA)
        self.store.close()
        with closing(SQLiteStateStore(self.path)) as reopened:
            self.assertEqual(reopened.load(SCOPE), updated)
            self.assertEqual(reopened.recover(SCOPE, NOW + timedelta(seconds=4)), ())
            self.assertEqual(reopened.read_terminal(intent.key), unknown)
            self.assertEqual(reopened.read_reconciliation(intent.key), record)
            with self.assertRaises(StateError):
                reopened.begin(intent)
            next_intent = _intent(updated, "next", "next")
            reopened.begin(next_intent)
            self.assertEqual(reopened.unresolved(SCOPE), (next_intent,))

    def test_reconciliation_rejects_inconclusive_stale_and_secret_evidence(self) -> None:
        initial = self.store.load(SCOPE)
        intent = _intent(initial)
        self._unknown(intent)
        record = self._review(intent)
        bad_outcome = replace(
            record.terminal.outcome, evidence=EvidenceLevel.PROTOCOL, state_changed=None
        )
        with self.assertRaises(StateError):
            replace(record, terminal=replace(record.terminal, outcome=bad_outcome))
        with self.assertRaises(StateError):
            replace(record, reviewer_id="")
        with self.assertRaises(StateError):
            replace(record, delta=DELTA)
        with self.assertRaises(StateError):
            replace(record, delta=StateDelta())
        for bad in (
            replace(record, expected_version=1),
            replace(record, action_digest="e" * 64),
            replace(record, scope=replace(SCOPE, destination="other")),
            replace(record, terminal=replace(record.terminal, observed_at=NOW)),
        ):
            with self.subTest(bad=bad), self.assertRaises(StateError):
                self.store.reconcile(bad)
        self.assertEqual(self.store.load(SCOPE), initial)
        self.assertEqual(self.store.unresolved(SCOPE), (intent,))
        self.assertIsNone(self.store.read_reconciliation(intent.key))

    def test_reconciliation_no_effect_and_evidence_replay(self) -> None:
        initial = self.store.load(SCOPE)
        intent = _intent(initial)
        unknown = self._unknown(intent)
        record = self._review(intent)
        rejected = ExecutionOutcome(
            intent.context, ExecutionStatus.REJECTED, EvidenceLevel.APPLICATION, False
        )
        record = replace(
            record,
            terminal=replace(record.terminal, outcome=rejected),
            delta=StateDelta(),
        )
        self.assertEqual(self.store.reconcile(record), initial)
        self.assertEqual(self.store.read_terminal(intent.key), unknown)
        self.assertEqual(self.store.read_reconciliation(intent.key), record)
        self.assertEqual(self.store.unresolved(SCOPE), ())
        other = _intent(initial, "next", "next")
        self._unknown(other)
        with self.assertRaises(StateError):
            self.store.reconcile(self._review(other))
        self.assertEqual(self.store.unresolved(SCOPE), (other,))
        self.assertIsNone(self.store.read_reconciliation(other.key))

    def test_reconciliation_transaction_failure_keeps_block(self) -> None:
        initial = self.store.load(SCOPE)
        intent = _intent(initial)
        unknown = self._unknown(intent)
        record = self._review(intent)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TRIGGER review_abort BEFORE UPDATE ON state_snapshots "
                "BEGIN SELECT RAISE(ABORT, 'fixture'); END"
            )
        with self.assertRaises(StateError):
            self.store.reconcile(record)
        self.assertEqual(self.store.load(SCOPE), initial)
        self.assertEqual(self.store.read_terminal(intent.key), unknown)
        self.assertIsNone(self.store.read_reconciliation(intent.key))
        self.assertEqual(self.store.unresolved(SCOPE), (intent,))

    def test_corrupt_reconciliation_does_not_clear_block(self) -> None:
        intent = _intent(self.store.load(SCOPE))
        self._unknown(intent)
        updated = self.store.reconcile(self._review(intent))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE reconciliation_records SET payload = '[]'")
        with self.assertRaises(StateError):
            self.store.unresolved(SCOPE)
        with self.assertRaises(StateError):
            self.store.begin(_intent(updated, "next", "next"))
        with self.assertRaises(StateError):
            self.store.recover(SCOPE, NOW + timedelta(seconds=4))

    def test_schema_v1_migration_preserves_pending_evidence(self) -> None:
        intent = _intent(self.store.load(SCOPE))
        self.store.begin(intent)
        self.store.close()
        # Reconstruct the exact legacy schema with its original pending row.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TABLE ledger_events")
            db.execute("DROP TABLE ledger_runs")
            db.execute("DROP TABLE reconciliation_records")
            db.execute("DROP INDEX one_pending_per_scope")
            db.execute(_SCHEMA_V1["one_unresolved_per_scope"])
            db.execute("PRAGMA user_version = 1")
        with closing(SQLiteStateStore(self.path)) as reopened:
            self.assertEqual(reopened.unresolved(SCOPE), (intent,))
            self.assertIsNone(reopened.read_terminal(intent.key))
            self.assertEqual(reopened.recover(SCOPE, NOW + timedelta(seconds=1)), (intent,))
            self.assertEqual(reopened.reconcile(self._review(intent)).version, 1)
            self.assertEqual(reopened.unresolved(SCOPE), ())
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (3,))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM ledger_runs").fetchone(), (0,))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM ledger_events").fetchone(), (0,))

    def test_schema_v2_migration_preserves_exact_legacy_rows(self) -> None:
        intent = _intent(self.store.load(SCOPE))
        unknown = self._unknown(intent)
        review = self._review(intent)
        updated = self.store.reconcile(review)
        committed = _intent(updated, "committed", "committed")
        self.store.begin(committed)
        terminal = _success(committed)
        updated = self.store.commit(committed, terminal, DELTA)
        pending = _intent(updated, "pending", "pending")
        self.store.begin(pending)
        self.store.close()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TABLE ledger_events")
            db.execute("DROP TABLE ledger_runs")
            db.execute("PRAGMA user_version = 2")
            before = (
                db.execute("SELECT * FROM state_snapshots ORDER BY scope").fetchall(),
                db.execute("SELECT * FROM action_records ORDER BY sequence").fetchall(),
                db.execute("SELECT * FROM reconciliation_records ORDER BY run_id").fetchall(),
            )
        backup = self.path.with_name("legacy-v2-backup.sqlite3")
        restored = self.path.with_name("legacy-v2-restored.sqlite3")
        original = self.path.read_bytes()
        manifest = backup_database(self.path, backup)
        self.assertEqual(manifest.schema_version, 2)
        restore_database(backup, restored, manifest)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(backup.read_bytes(), restored.read_bytes())
        with closing(sqlite3.connect(restored)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (2,))
            self.assertEqual(
                (
                    db.execute("SELECT * FROM state_snapshots ORDER BY scope").fetchall(),
                    db.execute("SELECT * FROM action_records ORDER BY sequence").fetchall(),
                    db.execute("SELECT * FROM reconciliation_records ORDER BY run_id").fetchall(),
                ),
                before,
            )
        with closing(SQLiteStateStore(restored)) as reopened:
            self.assertEqual(reopened.load(SCOPE), updated)
            self.assertEqual(reopened.read_terminal(intent.key), unknown)
            self.assertEqual(reopened.read_reconciliation(intent.key), review)
            self.assertEqual(reopened.read_terminal(committed.key), terminal)
            self.assertEqual(reopened.unresolved(SCOPE), (pending,))
        with closing(SQLiteStateStore(self.path)) as reopened:
            self.assertEqual(reopened.load(SCOPE), updated)
            self.assertEqual(reopened.read_terminal(intent.key), unknown)
            self.assertEqual(reopened.read_reconciliation(intent.key), review)
            self.assertEqual(reopened.read_terminal(committed.key), terminal)
            self.assertEqual(reopened.unresolved(SCOPE), (pending,))
            with self.assertRaises(StateError):
                reopened.begin(_intent(updated, "blocked", "blocked"))
        with closing(sqlite3.connect(self.path)) as db:
            after = (
                db.execute("SELECT * FROM state_snapshots ORDER BY scope").fetchall(),
                db.execute("SELECT * FROM action_records ORDER BY sequence").fetchall(),
                db.execute("SELECT * FROM reconciliation_records ORDER BY run_id").fetchall(),
            )
            self.assertEqual(after, before)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (3,))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM ledger_runs").fetchone(), (0,))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM ledger_events").fetchone(), (0,))

    def test_v3_migration_rollback_from_both_legacy_versions(self) -> None:
        class FailingMigration(SQLiteStateStore):
            def _validate_schema(self, version: int = SQLITE_SCHEMA_VERSION) -> None:
                super()._validate_schema(version)
                if version == SQLITE_SCHEMA_VERSION:
                    raise StateError("synthetic migration validation failure")

        for version in (1, 2):
            with self.subTest(version=version):
                path = self.path.with_name(f"legacy-{version}.sqlite3")
                with closing(SQLiteStateStore(path)) as store:
                    intent = _intent(store.load(SCOPE))
                    store.begin(intent)
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute("DROP TABLE ledger_events")
                    db.execute("DROP TABLE ledger_runs")
                    if version == 1:
                        db.execute("DROP TABLE reconciliation_records")
                        db.execute("DROP INDEX one_pending_per_scope")
                        db.execute(_SCHEMA_V1["one_unresolved_per_scope"])
                        db.execute("PRAGMA user_version = 1")
                    else:
                        db.execute("PRAGMA user_version = 2")
                    before = db.execute(
                        "SELECT name, sql FROM sqlite_master ORDER BY name"
                    ).fetchall()
                    rows = db.execute("SELECT * FROM action_records").fetchall()
                original = path.read_bytes()
                backup = path.with_name(f"legacy-{version}-backup.sqlite3")
                restored = path.with_name(f"legacy-{version}-restored.sqlite3")
                manifest = backup_database(path, backup)
                self.assertEqual(manifest.schema_version, version)
                self.assertEqual(BackupManifest.decode(manifest.encode()), manifest)
                backup_bytes = backup.read_bytes()
                self.assertEqual(path.read_bytes(), original)
                with self.assertRaises(StateError):
                    restore_database(backup, restored, replace(manifest, schema_version=3))
                self.assertFalse(restored.exists())
                with self.assertRaises(StateError):
                    FailingMigration(path)
                self.assertEqual(path.read_bytes(), original)
                restore_database(backup, restored, manifest)
                self.assertEqual(restored.read_bytes(), backup_bytes)
                with closing(sqlite3.connect(restored)) as db:
                    self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (version,))
                    self.assertEqual(
                        db.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall(),
                        before,
                    )
                    self.assertEqual(db.execute("SELECT * FROM action_records").fetchall(), rows)
                with closing(SQLiteStateStore(restored)) as reopened:
                    self.assertEqual(reopened.unresolved(SCOPE), (intent,))
                    self.assertIsNone(reopened.read_terminal(intent.key))
                self.assertEqual(backup.read_bytes(), backup_bytes)
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (version,))
                    self.assertEqual(
                        db.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall(),
                        before,
                    )
                    self.assertEqual(db.execute("SELECT * FROM action_records").fetchall(), rows)
                with closing(SQLiteStateStore(path)) as reopened:
                    self.assertEqual(reopened.unresolved(SCOPE), (intent,))

    def test_malformed_legacy_schema_is_not_migrated(self) -> None:
        self.store.close()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TABLE ledger_events")
            db.execute("DROP TABLE ledger_runs")
            db.execute("PRAGMA user_version = 2")
            db.execute("CREATE TABLE unexpected (value TEXT)")
        original = self.path.read_bytes()
        backup = self.path.with_name("invalid-legacy-backup.sqlite3")
        with self.assertRaises(StateError):
            backup_database(self.path, backup)
        self.assertFalse(backup.exists())
        self.assertEqual(self.path.read_bytes(), original)
        with self.assertRaises(StateError):
            SQLiteStateStore(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (2,))
            self.assertEqual(
                db.execute("SELECT name FROM sqlite_master WHERE name = 'ledger_runs'").fetchall(),
                [],
            )

    def test_fresh_v3_schema_enforces_foreign_key_and_sequence_bounds(self) -> None:
        self.store.close()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (3,))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    "INSERT INTO ledger_events VALUES (?, ?, ?, ?)",
                    ("scope", "run", 1, "[]"),
                )
            db.execute("INSERT INTO ledger_runs VALUES (?, ?, ?, ?)", ("scope", "run", 0, "[]"))
            for sequence in (0, 16385):
                with self.subTest(sequence=sequence), self.assertRaises(sqlite3.IntegrityError):
                    db.execute(
                        "INSERT INTO ledger_events VALUES (?, ?, ?, ?)",
                        ("scope", "run", sequence, "[]"),
                    )
            db.execute("INSERT INTO ledger_events VALUES (?, ?, ?, ?)", ("scope", "run", 1, "[]"))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    "INSERT INTO ledger_events VALUES (?, ?, ?, ?)",
                    ("scope", "run", 1, "[]"),
                )
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    "INSERT INTO ledger_runs VALUES (?, ?, ?, ?)",
                    ("other", "run", 0, "[]"),
                )
