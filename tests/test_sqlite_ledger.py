"""Temporary SQLite ledger baseline, append, query and rollback tests."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from taklebox.core.contracts import (
    EvidenceLevel,
    ExecutionOutcome,
    ExecutionStatus,
    JsonObject,
    OperationContext,
    ToolRef,
)
from taklebox.core.ledger import (
    MAX_QUERY_PAGE,
    ActionBinding,
    EventKind,
    EventReason,
    LedgerEvent,
)
from taklebox.core.policy import ActionEffect, ActionScope, EffectiveAction
from taklebox.core.state import (
    DispatchIntent,
    Fact,
    StateDelta,
    StateError,
    StateScope,
    StateSnapshot,
    TerminalRecord,
)
from taklebox.sqlite_state import SQLiteStateStore

SCOPE = StateScope("agent", "server", "target")
NOW = datetime(2026, 12, 15, tzinfo=UTC)
START = LedgerEvent(SCOPE, "run", 1, NOW, EventKind.RUN_STARTED)
PROPOSED = replace(START, sequence=2, kind=EventKind.PROPOSED, attempt=2)
BINDING = ActionBinding(
    SCOPE,
    "run",
    "actor",
    "action",
    ToolRef("server", "tool", "a" * 64),
    "b" * 64,
    "c" * 64,
    "d" * 64,
    "cfg",
    "pol",
    "int",
    0,
    ActionEffect.READ_ONLY,
)
VALIDATED = replace(PROPOSED, sequence=3, kind=EventKind.VALIDATED, binding=BINDING)
ALLOWED = replace(VALIDATED, sequence=4, kind=EventKind.POLICY_ALLOWED)
REFUSED = replace(ALLOWED, sequence=5, kind=EventKind.REFUSED, reason=EventReason.CANCELLED)
STOPPED = replace(START, sequence=6, kind=EventKind.RUN_STOPPED, reason=EventReason.CANCELLED)


class SQLiteLedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "ledger.sqlite3"
        self.store = SQLiteStateStore(self.path)
        self.addCleanup(self.store.close)

    def test_reopen_baseline_and_ordered_pages(self) -> None:
        baseline = self.store.start_ledger_run(START)
        self.assertEqual(baseline, StateSnapshot(SCOPE))
        events = (PROPOSED, VALIDATED, ALLOWED, REFUSED, STOPPED)
        self.store.append_ledger_events(SCOPE, "run", events)
        self.store.close()
        with closing(SQLiteStateStore(self.path)) as reopened:
            self.assertEqual(reopened.read_ledger_baseline(SCOPE, "run"), baseline)
            first = reopened.query_ledger_events(SCOPE, "run", limit=2)
            second = reopened.query_ledger_events(SCOPE, "run", after=2, limit=2)
            third = reopened.query_ledger_events(SCOPE, "run", after=4, limit=2)
            self.assertEqual(first + second + third, (START, *events))
            self.assertEqual(reopened.query_ledger_events(SCOPE, "run", after=6), ())
            self.assertEqual(reopened.load(SCOPE), baseline)

    def test_exact_scope_identity_and_bounds(self) -> None:
        self.store.start_ledger_run(START)
        other = replace(SCOPE, agent_id="other")
        for scope, run in ((other, "run"), (SCOPE, "different")):
            with self.subTest(scope=scope, run=run), self.assertRaises(StateError):
                self.store.query_ledger_events(scope, run)
            with self.assertRaises(StateError):
                self.store.read_ledger_baseline(scope, run)
        for after, limit in ((-1, 1), (2, 1), (True, 1), (0, 0), (0, MAX_QUERY_PAGE + 1)):
            with self.subTest(after=after, limit=limit), self.assertRaises(StateError):
                self.store.query_ledger_events(SCOPE, "run", after=after, limit=limit)
        for event in (START, replace(START, scope=other)):
            with self.assertRaises(StateError):
                self.store.start_ledger_run(event)
        self.assertEqual(self.store.query_ledger_events(SCOPE, "run"), (START,))

    def test_invalid_batch_never_appends_prefix(self) -> None:
        self.store.start_ledger_run(START)
        stale = replace(VALIDATED, binding=replace(BINDING, state_version=1))
        for events in (
            (),
            (PROPOSED, PROPOSED),
            (PROPOSED, stale),
            (PROPOSED,) * (MAX_QUERY_PAGE + 1),
            (PROPOSED, replace(VALIDATED, sequence=4)),
            (
                PROPOSED,
                VALIDATED,
                ALLOWED,
                replace(ALLOWED, sequence=5, kind=EventKind.DISPATCH_INTENT),
            ),
        ):
            with self.subTest(length=len(events)), self.assertRaises(StateError):
                self.store.append_ledger_events(SCOPE, "run", events)
            self.assertEqual(self.store.query_ledger_events(SCOPE, "run"), (START,))

    def test_trigger_failure_rolls_back_entire_batch(self) -> None:
        self.store.start_ledger_run(START)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TRIGGER fixture_abort BEFORE INSERT ON ledger_events "
                "WHEN NEW.sequence = 3 BEGIN SELECT RAISE(ABORT, 'fixture'); END"
            )
        with self.assertRaises(StateError):
            self.store.append_ledger_events(SCOPE, "run", (PROPOSED, VALIDATED))
        self.assertEqual(self.store.query_ledger_events(SCOPE, "run"), (START,))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TRIGGER fixture_abort")
        self.store.append_ledger_events(SCOPE, "run", (PROPOSED, VALIDATED))
        self.assertEqual(self.store.query_ledger_events(SCOPE, "run"), (START, PROPOSED, VALIDATED))

    def test_corrupt_suffix_fails_even_when_reading_first_page(self) -> None:
        self.store.start_ledger_run(START)
        self.store.append_ledger_events(SCOPE, "run", (PROPOSED, VALIDATED))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE ledger_events SET payload = '[]' WHERE sequence = 3")
        with self.assertRaises(StateError):
            self.store.query_ledger_events(SCOPE, "run", limit=1)
        with self.assertRaises(StateError):
            self.store.append_ledger_events(SCOPE, "run", (ALLOWED,))

    def test_legacy_state_and_ledger_run_identity(self) -> None:
        def intent_for(run_id: str, baseline: StateSnapshot) -> DispatchIntent:
            scope = ActionScope(
                "actor", "agent", run_id, "c" * 64, "cfg", "pol", "int", str(baseline.version)
            )
            action = EffectiveAction(
                scope,
                "d" * 64,
                "action",
                "call",
                BINDING.ref,
                SCOPE.destination,
                JsonObject(),
                ActionEffect.READ_ONLY,
            )
            return DispatchIntent.from_action(
                action, baseline, OperationContext(run_id, "call", 100), NOW
            )

        baseline = self.store.start_ledger_run(START)
        with self.assertRaises(StateError):
            self.store.begin(intent_for("run", baseline))
        legacy = intent_for("legacy", baseline)
        self.store.begin(legacy)
        with self.assertRaises(StateError):
            self.store.start_ledger_run(replace(START, run_id="pending"))
        with self.assertRaises(StateError):
            self.store.append_ledger_events(SCOPE, "run", (PROPOSED,))
        outcome = ExecutionOutcome(
            legacy.context, ExecutionStatus.SUCCESS, EvidenceLevel.APPLICATION, True
        )
        updated = self.store.commit(
            legacy, TerminalRecord(legacy.key, outcome, NOW), StateDelta((Fact("ready", True),))
        )
        self.assertEqual(updated.version, 1)
        with self.assertRaises(StateError):
            self.store.start_ledger_run(replace(START, run_id="legacy"))
        with self.assertRaises(StateError):
            self.store.append_ledger_events(SCOPE, "run", (PROPOSED,))
        self.assertEqual(self.store.read_ledger_baseline(SCOPE, "run"), baseline)
        self.assertEqual(self.store.start_ledger_run(replace(START, run_id="new")), updated)

    def test_run_start_rolls_back_on_event_write_failure(self) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TRIGGER fixture_abort BEFORE INSERT ON ledger_events "
                "BEGIN SELECT RAISE(ABORT, 'fixture'); END"
            )
        with self.assertRaises(StateError):
            self.store.start_ledger_run(START)
        with closing(sqlite3.connect(self.path)) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM ledger_runs").fetchone(), (0,))
            db.execute("DROP TRIGGER fixture_abort")
        self.assertEqual(self.store.start_ledger_run(START), StateSnapshot(SCOPE))
