"""Atomic ledger intent and terminal persistence in synthetic SQLite fixtures."""

import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from taklebox._export_codec import decode_export, encode_export
from taklebox._ledger_codec import encode_event
from taklebox._state_codec import encode_intent, encode_reconciliation
from taklebox.backup import BackupManifest, backup_database, restore_database
from taklebox.core.contracts import (
    EvidenceLevel,
    ExecutionOutcome,
    ExecutionStatus,
    JsonObject,
    OperationContext,
    ToolRef,
)
from taklebox.core.ledger import (
    MAX_EXPORT_BYTES,
    ActionBinding,
    EventKind,
    EventReason,
    LedgerEvent,
)
from taklebox.core.policy import ActionEffect, ActionScope, EffectiveAction
from taklebox.core.run_evidence import validate_evidence
from taklebox.core.state import (
    DispatchIntent,
    Fact,
    ReconciliationRecord,
    StateDelta,
    StateError,
    StateScope,
    TerminalRecord,
)
from taklebox.ledger_operator import reconcile_database, recover_database
from taklebox.replay import replay_export
from taklebox.sqlite_state import SQLiteStateStore

SCOPE = StateScope("agent", "server", "target")
NOW = datetime(2026, 12, 15, tzinfo=UTC)
START = LedgerEvent(SCOPE, "run", 1, NOW, EventKind.RUN_STARTED)
ACTION = EffectiveAction(
    ActionScope("actor", "agent", "run", "a" * 64, "cfg", "pol", "int", "0"),
    "b" * 64,
    "action",
    "call",
    ToolRef("server", "tool", "c" * 64),
    "target",
    JsonObject(),
    ActionEffect.READ_ONLY,
)
PROPOSED = replace(START, sequence=2, kind=EventKind.PROPOSED, attempt=2)
VALIDATED = replace(
    PROPOSED,
    sequence=3,
    kind=EventKind.VALIDATED,
    binding=ActionBinding.from_action(ACTION),
)
ALLOWED = replace(VALIDATED, sequence=4, kind=EventKind.POLICY_ALLOWED)
INTENT_EVENT = replace(ALLOWED, sequence=5, kind=EventKind.DISPATCH_INTENT)
DELTA = StateDelta((Fact("ready", True),))


class AtomicLedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "state.sqlite3"
        self.store = SQLiteStateStore(self.path)
        self.addCleanup(self.store.close)
        self.baseline = self.store.start_ledger_run(START)
        self.intent = DispatchIntent.from_action(
            ACTION,
            self.baseline,
            OperationContext("run", "call", 100),
            NOW,
        )
        self.store.append_ledger_events(SCOPE, "run", (PROPOSED, VALIDATED, ALLOWED))
        self.prefix = (START, PROPOSED, VALIDATED, ALLOWED)

    def _terminal(self, status: ExecutionStatus = ExecutionStatus.SUCCESS) -> TerminalRecord:
        outcome = ExecutionOutcome(
            self.intent.context,
            status,
            EvidenceLevel.APPLICATION if status == ExecutionStatus.SUCCESS else EvidenceLevel.NONE,
            True if status == ExecutionStatus.SUCCESS else None,
        )
        return TerminalRecord(self.intent.key, outcome, NOW + timedelta(seconds=1))

    def test_success_persists_exact_intent_and_terminal(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        self.assertEqual(self.store.unresolved(SCOPE), (self.intent,))
        self.assertIsNone(self.store.read_terminal(self.intent.key))
        self.assertEqual(self.store.query_ledger_events(SCOPE, "run"), (*self.prefix, INTENT_EVENT))
        terminal = self._terminal()
        updated = self.store.commit_ledger(self.intent, terminal, DELTA, invoked_at=NOW)
        self.assertEqual(updated.version, 1)
        self.assertEqual(updated.facts[0].source, self.intent.key)
        self.assertEqual(self.store.unresolved(SCOPE), ())
        self.store.close()
        with closing(SQLiteStateStore(self.path)) as reopened:
            self.assertEqual(reopened.load(SCOPE), updated)
            self.assertEqual(reopened.read_terminal(self.intent.key), terminal)
            events = reopened.query_ledger_events(SCOPE, "run")
            self.assertEqual(
                tuple(event.kind for event in events[4:]),
                (
                    EventKind.DISPATCH_INTENT,
                    EventKind.INVOCATION_OBSERVED,
                    EventKind.RESULT_CLASSIFIED,
                    EventKind.COMMITTED,
                ),
            )
            self.assertEqual(events[-1].source_sequence, events[-2].sequence)
            self.assertEqual(events[-1].outcome, events[-2].outcome)
            with self.assertRaises(StateError):
                reopened.commit_ledger(self.intent, terminal, DELTA, invoked_at=NOW)

    def test_binding_approval_and_capacity_fail_before_intent(self) -> None:
        for intent in (
            replace(self.intent, action_digest="d" * 64),
            replace(self.intent, approver_id="reviewer"),
        ):
            with self.assertRaises(StateError):
                self.store.begin_ledger(intent, ACTION, INTENT_EVENT)
        with patch("taklebox.sqlite_state.MAX_EVENT_COUNT", 9):
            with self.assertRaises(StateError):
                self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        with patch("taklebox.sqlite_state.MAX_EXPORT_BYTES", 300000):
            with self.assertRaises(StateError):
                self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        self.assertEqual(self.store.unresolved(SCOPE), ())
        self.assertEqual(self.store.query_ledger_events(SCOPE, "run"), self.prefix)

    def test_intent_and_terminal_rollback(self) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TRIGGER fixture_abort BEFORE INSERT ON ledger_events "
                "WHEN NEW.sequence = 5 BEGIN SELECT RAISE(ABORT, 'fixture'); END"
            )
        with self.assertRaises(StateError):
            self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        self.assertEqual(self.store.unresolved(SCOPE), ())
        self.assertEqual(self.store.query_ledger_events(SCOPE, "run"), self.prefix)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TRIGGER fixture_abort")
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TRIGGER fixture_abort BEFORE INSERT ON ledger_events "
                "WHEN NEW.sequence = 8 BEGIN SELECT RAISE(ABORT, 'fixture'); END"
            )
        with self.assertRaises(StateError):
            self.store.commit_ledger(self.intent, self._terminal(), DELTA, invoked_at=NOW)
        self.assertEqual(self.store.load(SCOPE), self.baseline)
        self.assertIsNone(self.store.read_terminal(self.intent.key))
        self.assertEqual(self.store.unresolved(SCOPE), (self.intent,))
        self.assertEqual(self.store.query_ledger_events(SCOPE, "run"), (*self.prefix, INTENT_EVENT))

    def test_legacy_bypass_and_unobserved_success_blocked(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        terminal = self._terminal()
        with self.assertRaises(StateError):
            self.store.commit(self.intent, terminal, DELTA)
        with self.assertRaises(StateError):
            self.store.recover(SCOPE, terminal.observed_at)
        with self.assertRaises(StateError):
            self.store.commit_ledger(self.intent, terminal, DELTA)
        self.assertIsNone(self.store.read_terminal(self.intent.key))
        self.assertEqual(self.store.unresolved(SCOPE), (self.intent,))

    def test_unknown_stops_without_advancing_state(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        terminal = self._terminal(ExecutionStatus.UNKNOWN)
        updated = self.store.commit_ledger(self.intent, terminal, StateDelta(), invoked_at=NOW)
        self.assertEqual(updated, self.baseline)
        self.assertEqual(self.store.read_terminal(self.intent.key), terminal)
        self.assertEqual(self.store.unresolved(SCOPE), (self.intent,))
        events = self.store.query_ledger_events(SCOPE, "run")
        self.assertEqual(events[-1].kind, EventKind.RUN_STOPPED)
        self.assertEqual(events[-1].reason, EventReason.UNCERTAIN)
        self.assertEqual(events[-2].kind, EventKind.COMMITTED)
        self.assertEqual(self.store.recover(SCOPE, terminal.observed_at), (self.intent,))

    def _review(self, unknown: TerminalRecord) -> ReconciliationRecord:
        observed = unknown.observed_at + timedelta(seconds=1)
        terminal = replace(self._terminal(), observed_at=observed)
        return ReconciliationRecord(
            SCOPE,
            self.intent.action_digest,
            self.intent.expected_version,
            "fixture-evidence",
            "fixture-reviewer",
            observed + timedelta(seconds=1),
            terminal,
            DELTA,
        )

    def test_recovery_and_review_preserve_unknown(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        self.store.close()
        observed = NOW + timedelta(seconds=2)
        with closing(SQLiteStateStore(self.path)) as reopened:
            self.assertEqual(reopened.recover_ledger(SCOPE, observed), (self.intent,))
            unknown = reopened.read_terminal(self.intent.key)
            assert unknown is not None
            self.assertEqual(unknown.outcome.status, ExecutionStatus.UNKNOWN)
            self.assertEqual(unknown.outcome.evidence, EvidenceLevel.NONE)
            self.assertEqual(reopened.load(SCOPE), self.baseline)
            events = reopened.query_ledger_events(SCOPE, "run")
            self.assertEqual(events[-2].kind, EventKind.RECOVERED_UNKNOWN)
            self.assertEqual(events[-2].source_sequence, INTENT_EVENT.sequence)
            self.assertEqual(events[-1].kind, EventKind.RUN_STOPPED)
            self.assertEqual(reopened.recover_ledger(SCOPE, observed), (self.intent,))
            self.assertEqual(reopened.query_ledger_events(SCOPE, "run"), events)
            record = self._review(unknown)
            with self.assertRaises(StateError):
                reopened.reconcile(record)
            updated = reopened.reconcile_ledger(record)
            self.assertEqual(updated.version, 1)
            self.assertEqual(reopened.read_terminal(self.intent.key), unknown)
            self.assertEqual(reopened.read_reconciliation(self.intent.key), record)
            self.assertEqual(reopened.unresolved(SCOPE), ())
            history = reopened.query_ledger_events(SCOPE, "run")
            self.assertEqual(history[:-1], events)
            self.assertEqual(history[-1].kind, EventKind.RECONCILED)
            self.assertEqual(history[-1].source_sequence, events[-2].sequence)
            self.assertEqual(history[-1].reviewer_id, record.reviewer_id)
            with self.assertRaises(StateError):
                reopened.reconcile_ledger(record)
        with closing(SQLiteStateStore(self.path)) as reopened:
            self.assertEqual(reopened.load(SCOPE), updated)
            self.assertEqual(reopened.recover_ledger(SCOPE, observed), ())
            self.assertEqual(reopened.read_reconciliation(self.intent.key), record)

    def test_recovery_and_reconciliation_rollback(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        observed = NOW + timedelta(seconds=2)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TRIGGER fixture_abort BEFORE INSERT ON ledger_events "
                "WHEN NEW.sequence = 7 BEGIN SELECT RAISE(ABORT, 'fixture'); END"
            )
        with self.assertRaises(StateError):
            self.store.recover_ledger(SCOPE, observed)
        self.assertIsNone(self.store.read_terminal(self.intent.key))
        self.assertEqual(self.store.query_ledger_events(SCOPE, "run"), (*self.prefix, INTENT_EVENT))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TRIGGER fixture_abort")
        self.store.recover_ledger(SCOPE, observed)
        unknown = self.store.read_terminal(self.intent.key)
        assert unknown is not None
        record = self._review(unknown)
        events = self.store.query_ledger_events(SCOPE, "run")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TRIGGER fixture_abort BEFORE INSERT ON ledger_events "
                "WHEN NEW.sequence = 8 BEGIN SELECT RAISE(ABORT, 'fixture'); END"
            )
        with self.assertRaises(StateError):
            self.store.reconcile_ledger(record)
        self.assertEqual(self.store.load(SCOPE), self.baseline)
        self.assertEqual(self.store.read_terminal(self.intent.key), unknown)
        self.assertIsNone(self.store.read_reconciliation(self.intent.key))
        self.assertEqual(self.store.unresolved(SCOPE), (self.intent,))
        self.assertEqual(self.store.query_ledger_events(SCOPE, "run"), events)

    def test_committed_unknown_review_and_missing_record_fail_closed(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        unknown = self._terminal(ExecutionStatus.UNKNOWN)
        self.store.commit_ledger(self.intent, unknown, StateDelta(), invoked_at=NOW)
        record = self._review(unknown)
        with self.assertRaises(StateError):
            self.store.reconcile_ledger(replace(record, action_digest="d" * 64))
        self.assertEqual(self.store.unresolved(SCOPE), (self.intent,))
        self.store.reconcile_ledger(record)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM reconciliation_records")
        with self.assertRaises(StateError):
            self.store.unresolved(SCOPE)
        with self.assertRaises(StateError):
            self.store.start_ledger_run(replace(START, run_id="new"))

    def test_process_exit_ledger_recovery(self) -> None:
        # Only a local marker stands in for invocation; never call an external tool.
        script = """
import os
import sys
from datetime import timedelta
from pathlib import Path

from taklebox._ledger_codec import decode_event
from taklebox._state_codec import decode_intent
from taklebox.core.contracts import EvidenceLevel, ExecutionOutcome, ExecutionStatus, JsonObject
from taklebox.core.policy import EffectiveAction
from taklebox.core.state import StateDelta, TerminalRecord
from taklebox.sqlite_state import SQLiteStateStore

path, encoded_intent, encoded_event, phase, marker = sys.argv[1:]
intent = decode_intent(encoded_intent)
event = decode_event(encoded_event)
binding = event.binding
assert binding is not None
action = EffectiveAction(
    intent.action_scope,
    binding.policy_digest,
    intent.key.action_id,
    intent.call_id,
    intent.ref,
    intent.scope.destination,
    JsonObject(),
    intent.effect,
)
store = SQLiteStateStore(Path(path))
store.begin_ledger(intent, action, event)
if phase != "before_send":
    Path(marker).write_text("synthetic send", encoding="utf-8")
if phase == "after_commit":
    outcome = ExecutionOutcome(
        intent.context, ExecutionStatus.SUCCESS, EvidenceLevel.PROTOCOL, None
    )
    terminal = TerminalRecord(intent.key, outcome, intent.created_at + timedelta(seconds=1))
    store.commit_ledger(intent, terminal, StateDelta(), invoked_at=intent.created_at)
os._exit(0)
"""
        for phase in ("before_send", "after_send", "after_commit"):
            with self.subTest(phase=phase):
                path = self.path.with_name(f"{phase}.sqlite3")
                marker = path.with_suffix(".marker")
                with closing(SQLiteStateStore(path)) as store:
                    store.start_ledger_run(START)
                    store.append_ledger_events(SCOPE, "run", (PROPOSED, VALIDATED, ALLOWED))
                args = [
                    sys.executable,
                    "-c",
                    script,
                    str(path),
                    encode_intent(self.intent),
                    encode_event(INTENT_EVENT),
                    phase,
                    str(marker),
                ]
                subprocess.run(args, check=True, timeout=10, capture_output=True)
                self.assertEqual(marker.exists(), phase != "before_send")
                with closing(SQLiteStateStore(path)) as reopened:
                    blocked = reopened.recover_ledger(SCOPE, NOW + timedelta(seconds=2))
                    terminal = reopened.read_terminal(self.intent.key)
                    assert terminal is not None
                    events = reopened.query_ledger_events(SCOPE, "run")
                    if phase == "after_commit":
                        self.assertEqual(blocked, ())
                        self.assertEqual(terminal.outcome.status, ExecutionStatus.SUCCESS)
                        self.assertEqual(events[-1].kind, EventKind.COMMITTED)
                    else:
                        self.assertEqual(blocked, (self.intent,))
                        self.assertEqual(terminal.outcome.status, ExecutionStatus.UNKNOWN)
                        self.assertEqual(events[-2].kind, EventKind.RECOVERED_UNKNOWN)
                        self.assertEqual(events[-1].kind, EventKind.RUN_STOPPED)
                    self.assertEqual(reopened.load(SCOPE), self.baseline)
                    replay = replay_export(reopened.export_ledger_run(SCOPE, "run"))
                    audit = json.loads(replay.report)
                    self.assertEqual(replay.snapshot, self.baseline)
                    self.assertEqual(replay.evidence.actions[0].terminal, terminal)
                    self.assertEqual(
                        audit["observed_local_invocations"], int(phase == "after_commit")
                    )
                    self.assertEqual(audit["recovered_unknown"], int(phase != "after_commit"))

    def test_export_pending_and_committed_read_only(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        original = self.path.read_bytes()
        pending = self.store.export_ledger_run(SCOPE, "run")
        self.assertEqual(self.path.read_bytes(), original)
        evidence = decode_export(pending)
        self.assertEqual(evidence.baseline, self.baseline)
        self.assertEqual(evidence.events, (*self.prefix, INTENT_EVENT))
        self.assertEqual(evidence.actions[0].intent, self.intent)
        self.assertIsNone(evidence.actions[0].terminal)
        self.assertEqual(validate_evidence(evidence), self.baseline)
        self.assertEqual(self.store.unresolved(SCOPE), (self.intent,))
        self.assertEqual(encode_export(evidence), pending)
        terminal = self._terminal()
        updated = self.store.commit_ledger(self.intent, terminal, DELTA, invoked_at=NOW)
        original = self.path.read_bytes()
        encoded = self.store.export_ledger_run(SCOPE, "run")
        self.assertEqual(self.path.read_bytes(), original)
        evidence = decode_export(encoded)
        self.assertEqual(evidence.actions[0].terminal, terminal)
        self.assertEqual(evidence.actions[0].delta, DELTA)
        self.assertEqual(validate_evidence(evidence), updated)
        self.assertEqual(encode_export(evidence), encoded)
        self.assertEqual(self.store.export_ledger_run(SCOPE, "run"), encoded)

    def test_export_recovery_reconciliation_and_corruption(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        self.store.recover_ledger(SCOPE, NOW + timedelta(seconds=2))
        unknown = self.store.read_terminal(self.intent.key)
        assert unknown is not None
        record = self._review(unknown)
        updated = self.store.reconcile_ledger(record)
        encoded = self.store.export_ledger_run(SCOPE, "run")
        evidence = decode_export(encoded)
        self.assertEqual(evidence.actions[0].terminal, unknown)
        self.assertEqual(evidence.actions[0].reconciliation, record)
        self.assertEqual(validate_evidence(evidence), updated)
        with self.assertRaises(StateError):
            decode_export(encoded.replace("fixture-reviewer", "different-reviewer"))
        with self.assertRaises(StateError):
            decode_export(encoded + " ")
        with self.assertRaises(StateError):
            encode_export(replace(evidence, actions=()))
        with self.assertRaises(StateError):
            self.store.export_ledger_run(replace(SCOPE, agent_id="other"), "run")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM reconciliation_records")
        with self.assertRaises(StateError):
            self.store.export_ledger_run(SCOPE, "run")

    def test_export_rejects_missing_action_and_invalid_delta(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        self.store.commit_ledger(self.intent, self._terminal(), DELTA, invoked_at=NOW)
        evidence = decode_export(self.store.export_ledger_run(SCOPE, "run"))
        changed = replace(evidence.actions[0], delta=StateDelta((Fact("ready", False),)))
        modified = replace(evidence, actions=(changed,))
        # A checksum detects corruption, not a deliberately re-signed fact change.
        self.assertNotEqual(validate_evidence(modified), validate_evidence(evidence))
        with self.assertRaises(StateError):
            encode_export(replace(evidence, actions=(replace(changed, delta=StateDelta()),)))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE action_records SET delta = ?", ('[[["ready",false]],[]]',))
        with self.assertRaises(StateError):
            self.store.export_ledger_run(SCOPE, "run")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM action_records")
        with self.assertRaises(StateError):
            self.store.export_ledger_run(SCOPE, "run")

    def test_export_bounds_and_unsupported_version(self) -> None:
        encoded = self.store.export_ledger_run(SCOPE, "run")
        with self.assertRaises(StateError):
            decode_export(encoded.replace("[1,", "[2,", 1))
        with patch("taklebox._export_codec.MAX_EXPORT_BYTES", len(encoded) - 1):
            with self.assertRaises(StateError):
                decode_export(encoded)
            with self.assertRaises(StateError):
                self.store.export_ledger_run(SCOPE, "run")
        with self.assertRaises(StateError):
            decode_export("x" * (MAX_EXPORT_BYTES + 1))
        self.assertEqual(self.store.query_ledger_events(SCOPE, "run"), self.prefix)

    def test_export_rejects_unlinked_or_partial_atomic_evidence(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        self.store.commit_ledger(self.intent, self._terminal(), DELTA, invoked_at=NOW)
        evidence = decode_export(self.store.export_ledger_run(SCOPE, "run"))
        action = evidence.actions[0]
        pending = replace(action, terminal=None, delta=None)
        for events in (evidence.events[:-2], evidence.events[:-1]):
            with self.assertRaises(StateError):
                encode_export(replace(evidence, events=events, actions=(pending,)))
        changed = replace(action, intent=replace(action.intent, action_digest="d" * 64))
        with self.assertRaises(StateError):
            encode_export(replace(evidence, actions=(changed,)))
        with self.assertRaises(StateError):
            encode_export(replace(evidence, actions=(action, action)))

    def test_replay_pending_recovered_and_reviewed(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        original = self.path.read_bytes()
        encoded = self.store.export_ledger_run(SCOPE, "run")
        pending = replay_export(encoded)
        report = json.loads(pending.report)
        self.assertEqual(pending.snapshot, self.baseline)
        self.assertEqual(report["coverage"], "incomplete_prefix")
        self.assertEqual(report["pending_intents"], 1)
        self.assertEqual(report["dispatch_intents"], 1)
        self.assertEqual(report["observed_local_invocations"], 0)
        self.assertEqual(report["committed"], 0)
        self.assertEqual(pending.report, replay_export(encoded).report)
        self.assertEqual(self.path.read_bytes(), original)

        self.store.recover_ledger(SCOPE, NOW + timedelta(seconds=2))
        unknown = self.store.read_terminal(self.intent.key)
        assert unknown is not None
        recovered = replay_export(self.store.export_ledger_run(SCOPE, "run"))
        report = json.loads(recovered.report)
        self.assertEqual(report["recovered_unknown"], 1)
        self.assertEqual(report["historical_unknown_terminals"], 1)
        self.assertEqual(report["observed_local_invocations"], 0)
        self.assertEqual(report["unresolved_unknown_attempt_sequence"], 2)
        self.assertEqual(report["pending_intents"], 0)

        review = self._review(unknown)
        updated = self.store.reconcile_ledger(review)
        original = self.path.read_bytes()
        encoded = self.store.export_ledger_run(SCOPE, "run")
        reviewed = replay_export(encoded)
        report = json.loads(reviewed.report)
        self.assertEqual(reviewed.snapshot, updated)
        self.assertEqual(reviewed.evidence.actions[0].terminal, unknown)
        self.assertEqual(reviewed.evidence.actions[0].delta, StateDelta())
        self.assertEqual(reviewed.evidence.actions[0].reconciliation, review)
        self.assertEqual(report["historical_unknown_terminals"], 1)
        self.assertIsNone(report["unresolved_unknown_attempt_sequence"])
        self.assertEqual(report["reviewed_reconciliations"], 1)
        self.assertEqual(report["observed_local_invocations"], 0)
        self.assertEqual(report["events"][-1]["source_sequence"], 6)
        self.assertNotIn("fixture-reviewer", reviewed.report)
        self.assertNotIn("fixture-evidence", reviewed.report)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(reviewed.report, replay_export(encoded).report)
        version, digest, payload = json.loads(encoded)
        changed = json.loads(payload)
        changed[-1] = []
        tampered = json.dumps(changed, ensure_ascii=True, separators=(",", ":"))
        resigned = json.dumps(
            [version, hashlib.sha256(tampered.encode("ascii")).hexdigest(), tampered],
            ensure_ascii=True,
            separators=(",", ":"),
        )
        corrupt = json.dumps([version, "0" * len(digest), payload], separators=(",", ":"))
        for malformed in (encoded + " ", encoded.replace("[1,", "[2,", 1), corrupt, resigned):
            with self.assertRaises(StateError):
                replay_export(malformed)
        with patch("taklebox.replay.MAX_REPORT_BYTES", 1):
            with self.assertRaises(StateError):
                replay_export(encoded)

    def test_replay_committed_unknown_keeps_invocation_evidence(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        terminal = self._terminal(ExecutionStatus.UNKNOWN)
        self.store.commit_ledger(self.intent, terminal, StateDelta(), invoked_at=NOW)
        replay = replay_export(self.store.export_ledger_run(SCOPE, "run"))
        report = json.loads(replay.report)
        self.assertEqual(replay.snapshot, self.baseline)
        self.assertEqual(replay.evidence.actions[0].terminal, terminal)
        self.assertEqual(report["observed_local_invocations"], 1)
        self.assertEqual(report["committed"], 1)
        self.assertEqual(report["historical_unknown_terminals"], 1)
        self.assertEqual(report["recovered_unknown"], 0)
        self.assertIsNone(report["events"][-2]["state_changed"])

    def test_backup_restore_exact_evidence_and_source_preservation(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        self.store.recover_ledger(SCOPE, NOW + timedelta(seconds=2))
        unknown = self.store.read_terminal(self.intent.key)
        assert unknown is not None
        review = self._review(unknown)
        updated = self.store.reconcile_ledger(review)
        encoded = self.store.export_ledger_run(SCOPE, "run")
        report = replay_export(encoded).report
        self.store.close()
        original = self.path.read_bytes()
        backup = self.path.with_name("backup.sqlite3")
        restored = self.path.with_name("restored.sqlite3")
        manifest = backup_database(self.path, backup)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(BackupManifest.decode(manifest.encode()), manifest)
        backup_bytes = backup.read_bytes()
        restore_database(backup, restored, manifest)
        self.assertEqual(restored.read_bytes(), backup_bytes)
        with closing(SQLiteStateStore(restored)) as reopened:
            self.assertEqual(reopened.load(SCOPE), updated)
            self.assertEqual(reopened.read_terminal(self.intent.key), unknown)
            self.assertEqual(reopened.read_reconciliation(self.intent.key), review)
            self.assertEqual(reopened.unresolved(SCOPE), ())
            restored_export = reopened.export_ledger_run(SCOPE, "run")
            self.assertEqual(restored_export, encoded)
            self.assertEqual(replay_export(restored_export).report, report)
        self.assertEqual(backup.read_bytes(), backup_bytes)
        self.assertEqual(self.path.read_bytes(), original)

    def test_backup_restore_pending_intent_is_not_recovered_implicitly(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        encoded = self.store.export_ledger_run(SCOPE, "run")
        self.store.close()
        backup = self.path.with_name("backup.sqlite3")
        restored = self.path.with_name("restored.sqlite3")
        manifest = backup_database(self.path, backup)
        restore_database(backup, restored, manifest)
        with closing(SQLiteStateStore(restored)) as reopened:
            self.assertEqual(reopened.unresolved(SCOPE), (self.intent,))
            self.assertIsNone(reopened.read_terminal(self.intent.key))
            self.assertEqual(reopened.export_ledger_run(SCOPE, "run"), encoded)
            with self.assertRaises(StateError):
                reopened.start_ledger_run(replace(START, run_id="new"))

    def test_backup_restore_failures_never_publish_or_overwrite(self) -> None:
        self.store.close()
        original = self.path.read_bytes()
        backup = self.path.with_name("backup.sqlite3")
        restored = self.path.with_name("restored.sqlite3")
        manifest = backup_database(self.path, backup)
        before = backup.read_bytes()
        for target in (self.path, backup):
            with self.assertRaises(StateError):
                backup_database(self.path, target)
            with self.assertRaises(StateError):
                restore_database(backup, target, manifest)
        for invalid in (
            replace(manifest, sha256="0" * 64),
            replace(manifest, byte_count=manifest.byte_count - 1),
        ):
            with self.assertRaises(StateError):
                restore_database(backup, restored, invalid)
            self.assertFalse(restored.exists())
        with patch("taklebox.backup.MAX_BACKUP_ROWS", 0):
            with self.assertRaises(StateError):
                restore_database(backup, restored, manifest)
        self.assertFalse(restored.exists())
        with patch("taklebox.backup._publish", side_effect=OSError("fixture")):
            with self.assertRaises(StateError):
                restore_database(backup, restored, manifest)
        self.assertFalse(restored.exists())
        sidecar = Path(str(restored) + "-wal")
        sidecar.write_bytes(b"owned fixture")
        with self.assertRaises(StateError):
            restore_database(backup, restored, manifest)
        self.assertEqual(sidecar.read_bytes(), b"owned fixture")
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(backup.read_bytes(), before)
        sidecar.unlink()
        link = self.path.with_name("linked.sqlite3")
        link.symlink_to(backup)
        with self.assertRaises(StateError):
            restore_database(link, restored, manifest)
        self.assertTrue(link.is_symlink())
        link.unlink()
        backup.write_bytes(before[:-1])
        with self.assertRaises(StateError):
            restore_database(backup, restored, manifest)
        self.assertFalse(restored.exists())
        self.assertEqual(backup.read_bytes(), before[:-1])
        self.assertEqual(set(self.path.parent.iterdir()), {self.path, backup})
        for invalid_text in (manifest.encode() + " ", "[]", "x" * 257):
            with self.assertRaises(StateError):
                BackupManifest.decode(invalid_text)

    def test_backup_rejects_structurally_invalid_history_and_version(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        self.store.commit_ledger(self.intent, self._terminal(), DELTA, invoked_at=NOW)
        self.store.close()
        backup = self.path.with_name("backup.sqlite3")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE action_records SET delta = ?", ('[[["ready",false]],[]]',))
        original = self.path.read_bytes()
        with self.assertRaises(StateError):
            backup_database(self.path, backup)
        self.assertFalse(backup.exists())
        self.assertEqual(self.path.read_bytes(), original)
        invalid = self.path.read_bytes()
        forged = BackupManifest(len(invalid), hashlib.sha256(invalid).hexdigest())
        restored = self.path.with_name("restored.sqlite3")
        with self.assertRaises(StateError):
            restore_database(self.path, restored, forged)
        self.assertFalse(restored.exists())
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA user_version = 99")
        original = self.path.read_bytes()
        with self.assertRaises(StateError):
            backup_database(self.path, backup)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(backup.exists())
        with patch("taklebox.backup.MAX_BACKUP_BYTES", 1):
            with self.assertRaises(StateError):
                backup_database(self.path, backup)
        self.assertEqual(set(self.path.parent.iterdir()), {self.path})

    def test_operator_recovery_preserves_pending_backup_and_unknown_history(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        other = replace(SCOPE, agent_id="other")
        self.store.start_ledger_run(replace(START, scope=other, run_id="other"))
        original = self.store.export_ledger_run(SCOPE, "run")
        other_original = self.store.export_ledger_run(other, "other")
        self.store.close()
        backup_dir = self.path.with_name("before")
        with patch("taklebox.ledger_operator.datetime") as clock:
            clock.now.return_value = NOW + timedelta(seconds=2)
            result = recover_database(
                self.path, SCOPE, backup_dir, confirm_exclusive=True, apply=True
            )
        self.assertEqual(
            result,
            {
                "backup_verified": True,
                "newly_recovered_unknown": 1,
                "unresolved": 1,
                "scope_blocked": True,
                "execution_enabled": False,
            },
        )
        manifest = BackupManifest.decode((backup_dir / "manifest.json").read_text(encoding="ascii"))
        restored = self.path.with_name("restored.sqlite3")
        restore_database(backup_dir / "backup.sqlite3", restored, manifest)
        with closing(SQLiteStateStore(restored, read_only=True)) as store:
            self.assertEqual(store.export_ledger_run(SCOPE, "run"), original)
            self.assertIsNone(store.read_terminal(self.intent.key))
        with closing(SQLiteStateStore(self.path, read_only=True)) as store:
            terminal = store.read_terminal(self.intent.key)
            assert terminal is not None
            self.assertEqual(terminal.outcome.status, ExecutionStatus.UNKNOWN)
            self.assertEqual(store.load(SCOPE), self.baseline)
            self.assertEqual(store.export_ledger_run(other, "other"), other_original)
            replay = replay_export(store.export_ledger_run(SCOPE, "run"))
            self.assertEqual(replay.snapshot, self.baseline)
            self.assertEqual(replay.evidence.events[-2].kind, EventKind.RECOVERED_UNKNOWN)
            self.assertEqual(replay.evidence.events[-1].kind, EventKind.RUN_STOPPED)
        before = self.path.read_bytes()
        again = recover_database(
            self.path, SCOPE, self.path.with_name("again"), confirm_exclusive=True, apply=True
        )
        self.assertEqual(again["newly_recovered_unknown"], 0)
        self.assertEqual(again["unresolved"], 1)
        self.assertEqual(self.path.read_bytes(), before)

    def test_operator_recovery_rolls_back_after_append_failure(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        self.store.close()
        before = self.path.read_bytes()
        backup_dir = self.path.with_name("before")
        with (
            patch("taklebox.ledger_operator.datetime") as clock,
            patch.object(SQLiteStateStore, "_append_ledger", side_effect=StateError("fixture")),
        ):
            clock.now.return_value = NOW + timedelta(seconds=2)
            with self.assertRaises(StateError):
                recover_database(self.path, SCOPE, backup_dir, confirm_exclusive=True, apply=True)
        self.assertTrue((backup_dir / "manifest.json").is_file())
        self.assertEqual(self.path.read_bytes(), before)
        with closing(SQLiteStateStore(self.path, read_only=True)) as store:
            self.assertIsNone(store.read_terminal(self.intent.key))
            self.assertEqual(store.unresolved(SCOPE), (self.intent,))
            self.assertEqual(store.query_ledger_events(SCOPE, "run"), (*self.prefix, INTENT_EVENT))

    def test_operator_recovery_refuses_failed_backup_sync(self) -> None:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        self.store.close()
        before = self.path.read_bytes()
        backup_dir = self.path.with_name("before")
        with patch("taklebox.ledger_operator.os.fsync", side_effect=OSError("fixture")):
            with self.assertRaises(OSError):
                recover_database(self.path, SCOPE, backup_dir, confirm_exclusive=True, apply=True)
        self.assertEqual(self.path.read_bytes(), before)
        with closing(SQLiteStateStore(self.path, read_only=True)) as store:
            self.assertIsNone(store.read_terminal(self.intent.key))
            self.assertEqual(store.unresolved(SCOPE), (self.intent,))

    def _operator_review(self) -> tuple[TerminalRecord, ReconciliationRecord, Path]:
        self.store.begin_ledger(self.intent, ACTION, INTENT_EVENT)
        self.store.recover_ledger(SCOPE, NOW + timedelta(seconds=2))
        unknown = self.store.read_terminal(self.intent.key)
        assert unknown is not None
        record = self._review(unknown)
        # Use the decoded historical context, including its canonical float deadline.
        outcome = replace(record.terminal.outcome, context=unknown.outcome.context)
        record = replace(record, terminal=replace(record.terminal, outcome=outcome))
        self.store.close()
        path = self.path.with_name("review.json")
        path.touch(mode=0o600, exist_ok=False)
        path.write_text(encode_reconciliation(record), encoding="ascii")
        return unknown, record, path

    def _reconcile_args(self, review: Path, backup: Path) -> list[str]:
        return [
            sys.executable,
            "-m",
            "taklebox",
            "ledger",
            "reconcile",
            str(self.path),
            "--agent",
            "agent",
            "--server",
            "server",
            "--destination",
            "target",
            "--review",
            str(review),
            "--backup-dir",
            str(backup),
            "--confirm-exclusive",
            "--apply",
            "--confirm-reviewed",
        ]

    def test_operator_reconcile_cli_preserves_unknown_and_backup(self) -> None:
        unknown, record, review = self._operator_review()
        before = review.read_bytes()
        backup = self.path.with_name("before")
        args = self._reconcile_args(review, backup)
        missing = subprocess.run(args[:-1], capture_output=True, text=True, timeout=5, check=False)
        self.assertEqual(missing.returncode, 2)
        self.assertFalse(backup.exists())
        result = subprocess.run(args, capture_output=True, text=True, timeout=5, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            json.loads(result.stdout),
            {
                "backup_verified": True,
                "reconciled": 1,
                "state_version": 1,
                "scope_blocked": False,
                "execution_enabled": False,
            },
        )
        self.assertFalse(result.stderr)
        self.assertEqual(review.read_bytes(), before)
        manifest = BackupManifest.decode((backup / "manifest.json").read_text(encoding="ascii"))
        restored = self.path.with_name("restored.sqlite3")
        restore_database(backup / "backup.sqlite3", restored, manifest)
        with closing(SQLiteStateStore(restored, read_only=True)) as store:
            self.assertEqual(store.read_terminal(self.intent.key), unknown)
            self.assertIsNone(store.read_reconciliation(self.intent.key))
            self.assertEqual(store.unresolved(SCOPE), (self.intent,))
        with closing(SQLiteStateStore(self.path, read_only=True)) as store:
            self.assertEqual(store.read_terminal(self.intent.key), unknown)
            self.assertEqual(store.read_reconciliation(self.intent.key), record)
            self.assertEqual(store.unresolved(SCOPE), ())
            replay = replay_export(store.export_ledger_run(SCOPE, "run"))
            self.assertEqual(replay.snapshot, store.load(SCOPE))
            self.assertEqual(replay.evidence.events[-1].kind, EventKind.RECONCILED)
        original = self.path.read_bytes()
        duplicate = self._reconcile_args(review, self.path.with_name("duplicate"))
        result = subprocess.run(duplicate, capture_output=True, text=True, timeout=5, check=False)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "taklebox: operation failed\n")
        self.assertFalse(result.stdout)
        self.assertEqual(self.path.read_bytes(), original)

    def test_operator_reconcile_no_effect_keeps_version(self) -> None:
        unknown, record, review = self._operator_review()
        terminal = replace(
            record.terminal,
            outcome=ExecutionOutcome(
                unknown.outcome.context, ExecutionStatus.REJECTED, EvidenceLevel.APPLICATION, False
            ),
        )
        record = replace(record, terminal=terminal, delta=StateDelta())
        review.write_text(encode_reconciliation(record), encoding="ascii")
        result = reconcile_database(
            self.path,
            SCOPE,
            self.path.with_name("before"),
            review,
            confirm_exclusive=True,
            confirm_reviewed=True,
            apply=True,
        )
        self.assertEqual(result["state_version"], 0)
        with closing(SQLiteStateStore(self.path, read_only=True)) as store:
            self.assertEqual(store.read_terminal(self.intent.key), unknown)
            self.assertEqual(store.load(SCOPE), self.baseline)
            self.assertEqual(store.read_reconciliation(self.intent.key), record)
            self.assertEqual(store.unresolved(SCOPE), ())

    def test_operator_reconcile_rejects_mismatch_and_rolls_back(self) -> None:
        unknown, record, review = self._operator_review()
        original = self.path.read_bytes()
        wrong_key = replace(record.terminal.key, action_id="other")
        wrong_context = replace(record.terminal.outcome.context, deadline=200.0)
        wrong_outcome = replace(record.terminal.outcome, context=wrong_context)
        for index, invalid in enumerate(
            (
                replace(record, scope=replace(SCOPE, agent_id="other")),
                replace(record, terminal=replace(record.terminal, key=wrong_key)),
                replace(record, terminal=replace(record.terminal, outcome=wrong_outcome)),
                replace(record, action_digest="f" * 64),
                replace(record, expected_version=1),
                replace(
                    record,
                    terminal=replace(
                        record.terminal, observed_at=unknown.observed_at - timedelta(days=1)
                    ),
                ),
                replace(record, reviewed_at=datetime.now(UTC) + timedelta(days=1)),
            )
        ):
            review.write_text(encode_reconciliation(invalid), encoding="ascii")
            with self.assertRaises(StateError):
                reconcile_database(
                    self.path,
                    SCOPE,
                    self.path.with_name(f"invalid-{index}"),
                    review,
                    confirm_exclusive=True,
                    confirm_reviewed=True,
                    apply=True,
                )
            self.assertEqual(self.path.read_bytes(), original)
        canonical = encode_reconciliation(record)
        for index, field in enumerate((3, 4)):
            row = json.loads(canonical)
            row[field] = ""
            review.write_text(json.dumps(row, separators=(",", ":")), encoding="ascii")
            with self.assertRaises(StateError):
                reconcile_database(
                    self.path,
                    SCOPE,
                    self.path.with_name(f"bad-id-{index}"),
                    review,
                    confirm_exclusive=True,
                    confirm_reviewed=True,
                    apply=True,
                )
            self.assertEqual(self.path.read_bytes(), original)
        for index, encoded in enumerate(
            (
                canonical + "\n",
                canonical.replace('"APPLICATION"', '"PROTOCOL"'),
                canonical.replace('["ready",true]', '["ready","private"]'),
                canonical.replace('"APPLICATION",true', '"APPLICATION",false'),
            )
        ):
            self.assertNotEqual(encoded, canonical)
            review.write_text(encoded, encoding="ascii")
            with self.assertRaises(StateError):
                reconcile_database(
                    self.path,
                    SCOPE,
                    self.path.with_name(f"bad-record-{index}"),
                    review,
                    confirm_exclusive=True,
                    confirm_reviewed=True,
                    apply=True,
                )
            self.assertEqual(self.path.read_bytes(), original)
        review.write_text(canonical, encoding="ascii")
        with (
            patch.object(SQLiteStateStore, "_append_ledger", side_effect=StateError("fixture")),
            self.assertRaises(StateError),
        ):
            reconcile_database(
                self.path,
                SCOPE,
                self.path.with_name("rollback"),
                review,
                confirm_exclusive=True,
                confirm_reviewed=True,
                apply=True,
            )
        self.assertEqual(self.path.read_bytes(), original)
        with closing(SQLiteStateStore(self.path, read_only=True)) as store:
            self.assertEqual(store.read_terminal(self.intent.key), unknown)
            self.assertIsNone(store.read_reconciliation(self.intent.key))
            self.assertEqual(store.unresolved(SCOPE), (self.intent,))
