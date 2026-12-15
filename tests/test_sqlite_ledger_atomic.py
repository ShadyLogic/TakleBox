"""Atomic ledger intent and terminal persistence in synthetic SQLite fixtures."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from taklebox.core.contracts import (
    EvidenceLevel,
    ExecutionOutcome,
    ExecutionStatus,
    JsonObject,
    OperationContext,
    ToolRef,
)
from taklebox.core.ledger import ActionBinding, EventKind, EventReason, LedgerEvent
from taklebox.core.policy import ActionEffect, ActionScope, EffectiveAction
from taklebox.core.state import (
    DispatchIntent,
    Fact,
    StateDelta,
    StateError,
    StateScope,
    TerminalRecord,
)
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
