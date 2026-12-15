"""Local SQLite state adapter; serial trusted callers and bounded typed records only."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from taklebox._state_codec import (
    decode_delta,
    decode_intent,
    decode_reconciliation,
    decode_snapshot,
    decode_terminal,
    encode_delta,
    encode_intent,
    encode_reconciliation,
    encode_snapshot,
    encode_terminal,
    scope_key,
)
from taklebox.core.contracts import EvidenceLevel, ExecutionOutcome, ExecutionStatus
from taklebox.core.state import (
    ActionKey,
    DispatchIntent,
    ReconciliationRecord,
    StateDelta,
    StateError,
    StateScope,
    StateSnapshot,
    TerminalRecord,
    apply_reconciliation,
    apply_terminal,
)

SQLITE_SCHEMA_VERSION = 3

_SCHEMA_V1 = {
    "state_snapshots": """
        CREATE TABLE state_snapshots (
            scope TEXT PRIMARY KEY NOT NULL,
            version INTEGER NOT NULL CHECK(version >= 0),
            payload TEXT NOT NULL CHECK(length(payload) <= 1048576)
        ) STRICT
    """,
    "action_records": """
        CREATE TABLE action_records (
            sequence INTEGER PRIMARY KEY,
            scope TEXT NOT NULL REFERENCES state_snapshots(scope),
            run_id TEXT NOT NULL,
            action_id TEXT NOT NULL,
            call_id TEXT NOT NULL,
            intent TEXT NOT NULL CHECK(length(intent) <= 1048576),
            status TEXT NOT NULL CHECK(status IN (
                'PENDING', 'SUCCESS', 'REJECTED', 'DENIED', 'INVALID',
                'TIMEOUT', 'UNAVAILABLE', 'UNKNOWN'
            )),
            terminal TEXT CHECK(length(terminal) <= 1048576),
            delta TEXT CHECK(length(delta) <= 1048576),
            state_version INTEGER CHECK(state_version >= 0),
            UNIQUE(run_id, action_id),
            UNIQUE(run_id, call_id),
            CHECK(
                (status = 'PENDING' AND terminal IS NULL AND delta IS NULL
                    AND state_version IS NULL)
                OR
                (status <> 'PENDING' AND terminal IS NOT NULL AND delta IS NOT NULL
                    AND state_version IS NOT NULL)
            )
        ) STRICT
    """,
    "one_unresolved_per_scope": """
        CREATE UNIQUE INDEX one_unresolved_per_scope ON action_records(scope)
        WHERE status IN ('PENDING', 'UNKNOWN')
    """,
}


_SCHEMA_V2 = {
    **{name: sql for name, sql in _SCHEMA_V1.items() if name != "one_unresolved_per_scope"},
    "one_pending_per_scope": """
        CREATE UNIQUE INDEX one_pending_per_scope ON action_records(scope)
        WHERE status = 'PENDING'
    """,
    "reconciliation_records": """
        CREATE TABLE reconciliation_records (
            run_id TEXT NOT NULL,
            action_id TEXT NOT NULL,
            evidence_id TEXT NOT NULL UNIQUE,
            payload TEXT NOT NULL CHECK(length(payload) <= 1048576),
            state_version INTEGER NOT NULL CHECK(state_version >= 0),
            PRIMARY KEY(run_id, action_id),
            FOREIGN KEY(run_id, action_id) REFERENCES action_records(run_id, action_id)
        ) STRICT
    """,
}


# Additive schema only. The ledger-aware transactional operations arrive in
# subsequent increments; legacy action rows are never synthesized into events.
_SCHEMA_V3_ADDITIONS = {
    "ledger_runs": """
        CREATE TABLE ledger_runs (
            scope TEXT NOT NULL,
            run_id TEXT NOT NULL UNIQUE,
            baseline_version INTEGER NOT NULL CHECK(baseline_version >= 0),
            baseline TEXT NOT NULL CHECK(length(baseline) <= 1048576),
            PRIMARY KEY(scope, run_id)
        ) STRICT
    """,
    "ledger_events": """
        CREATE TABLE ledger_events (
            scope TEXT NOT NULL,
            run_id TEXT NOT NULL,
            sequence INTEGER NOT NULL CHECK(sequence BETWEEN 1 AND 16384),
            payload TEXT NOT NULL CHECK(length(payload) <= 65536),
            PRIMARY KEY(scope, run_id, sequence),
            FOREIGN KEY(scope, run_id) REFERENCES ledger_runs(scope, run_id)
        ) STRICT
    """,
}

_SCHEMA = {**_SCHEMA_V2, **_SCHEMA_V3_ADDITIONS}


class SQLiteStateStore:
    """File-backed state/intent port, not a credential vault or tamper-proof ledger."""

    def __init__(self, path: Path) -> None:
        try:
            existing = path.exists()
            self._db = sqlite3.connect(path, timeout=0.25, isolation_level=None)
        except Exception:
            raise StateError("state store unavailable") from None
        try:
            version = self._db.execute("PRAGMA user_version").fetchone()
            if existing:
                if version == (1,):
                    self._validate_schema(1)
                elif version == (2,):
                    self._validate_schema(2)
                else:
                    self._validate_schema()
            self._db.execute("PRAGMA foreign_keys = ON")
            if self._db.execute("PRAGMA journal_mode = DELETE").fetchone() != ("delete",):
                raise StateError("required journal mode unavailable")
            self._db.execute("PRAGMA synchronous = FULL")
            if self._db.execute("PRAGMA synchronous").fetchone() != (2,):
                raise StateError("required synchronization unavailable")
            if self._db.execute("PRAGMA foreign_keys").fetchone() != (1,):
                raise StateError("foreign keys unavailable")
            if not existing:
                with self._transaction():
                    for statement in _SCHEMA.values():
                        self._db.execute(statement)
                    self._db.execute("PRAGMA user_version = 3")
                    self._validate_schema()
                    self._validate_integrity()
            elif version in ((1,), (2,)):
                # Both legacy migrations are one transaction, including validation.
                with self._transaction():
                    if version == (1,):
                        self._validate_schema(1)
                        self._validate_integrity()
                        self._db.execute("DROP INDEX one_unresolved_per_scope")
                        self._db.execute(_SCHEMA_V2["one_pending_per_scope"])
                        self._db.execute(_SCHEMA_V2["reconciliation_records"])
                        self._db.execute("PRAGMA user_version = 2")
                    self._validate_schema(2)
                    self._validate_integrity()
                    for statement in _SCHEMA_V3_ADDITIONS.values():
                        self._db.execute(statement)
                    self._db.execute("PRAGMA user_version = 3")
                    self._validate_schema()
                    self._validate_integrity()
            self._validate_schema()
            self._validate_integrity()
        except Exception:
            self._db.close()
            raise StateError("state store initialization failed") from None

    def _validate_integrity(self) -> None:
        if self._db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise StateError("state store integrity check failed")
        if self._db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise StateError("state store foreign key check failed")

    def _validate_schema(self, version: int = SQLITE_SCHEMA_VERSION) -> None:
        if self._db.execute("PRAGMA user_version").fetchone() != (version,):
            raise StateError("unsupported state store schema version")
        rows = self._db.execute(
            "SELECT name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
        ).fetchall()
        actual = {name: " ".join(sql.split()) for name, sql in rows}
        schema = {1: _SCHEMA_V1, 2: _SCHEMA_V2, 3: _SCHEMA}.get(version)
        if schema is None:
            raise StateError("unsupported state store schema version")
        expected = {name: " ".join(sql.split()) for name, sql in schema.items()}
        if actual != expected:
            raise StateError("unexpected state store schema")

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        try:
            with self._db:
                self._db.execute("BEGIN IMMEDIATE")
                yield
        except StateError:
            raise
        except Exception:
            raise StateError("state store operation failed") from None

    def close(self) -> None:
        self._db.close()

    def _load(self, scope: StateScope) -> StateSnapshot:
        row = self._db.execute(
            "SELECT version, payload FROM state_snapshots WHERE scope = ?", (scope_key(scope),)
        ).fetchone()
        if row is None:
            return StateSnapshot(scope)
        snapshot = decode_snapshot(row[1])
        if snapshot.scope != scope or snapshot.version != row[0]:
            raise StateError("state snapshot identity mismatch")
        return snapshot

    def load(self, scope: StateScope) -> StateSnapshot:
        with self._transaction():
            return self._load(scope)

    def begin(self, intent: DispatchIntent) -> None:
        with self._transaction():
            encoded = encode_intent(intent)
            if decode_intent(encoded) != intent:
                raise StateError("invalid intent encoding")
            snapshot = self._load(intent.scope)
            if snapshot.version != intent.expected_version:
                raise StateError("stale dispatch intent")
            key = scope_key(intent.scope)
            if self._unresolved(intent.scope):
                raise StateError("unresolved dispatch intent")
            self._db.execute(
                "INSERT INTO state_snapshots(scope, version, payload) VALUES(?, ?, ?) "
                "ON CONFLICT(scope) DO NOTHING",
                (key, snapshot.version, encode_snapshot(snapshot)),
            )
            self._db.execute(
                "INSERT INTO action_records(scope, run_id, action_id, call_id, intent, status) "
                "VALUES(?, ?, ?, ?, ?, 'PENDING')",
                (key, intent.key.run_id, intent.key.action_id, intent.call_id, encoded),
            )

    def _stored_intent(self, key: ActionKey) -> tuple[DispatchIntent, str, TerminalRecord | None]:
        row = self._db.execute(
            "SELECT scope, call_id, intent, status, terminal, delta, state_version "
            "FROM action_records WHERE run_id = ? AND action_id = ?",
            (key.run_id, key.action_id),
        ).fetchone()
        if row is None:
            raise StateError("dispatch intent unavailable")
        intent = decode_intent(row[2])
        if intent.key != key or scope_key(intent.scope) != row[0] or intent.call_id != row[1]:
            raise StateError("dispatch intent identity mismatch")
        status = row[3]
        if status == "PENDING":
            if any(value is not None for value in row[4:]):
                raise StateError("invalid pending record")
            return intent, status, None
        terminal = decode_terminal(row[4])
        delta = decode_delta(row[5])
        changed = terminal.outcome.state_changed is True
        if (
            terminal.key != key
            or terminal.outcome.context != intent.context
            or terminal.observed_at < intent.created_at
            or terminal.outcome.status.value != status
            or changed != (not delta.empty)
            or row[6] != intent.expected_version + int(changed)
        ):
            raise StateError("invalid terminal record")
        return intent, status, terminal

    def commit(
        self, intent: DispatchIntent, terminal: TerminalRecord, delta: StateDelta
    ) -> StateSnapshot:
        with self._transaction():
            stored, status, _ = self._stored_intent(intent.key)
            if stored != intent or status != "PENDING":
                raise StateError("intent not current or already terminal")
            snapshot = self._load(intent.scope)
            updated = apply_terminal(snapshot, intent, terminal, delta)
            state_payload = encode_snapshot(updated)
            terminal_payload = encode_terminal(terminal)
            delta_payload = encode_delta(delta)
            if (
                decode_snapshot(state_payload) != updated
                or decode_terminal(terminal_payload) != terminal
                or decode_delta(delta_payload) != delta
            ):
                raise StateError("invalid terminal encoding")
            result = self._db.execute(
                "UPDATE action_records SET status = ?, terminal = ?, delta = ?, state_version = ? "
                "WHERE run_id = ? AND action_id = ? AND status = 'PENDING'",
                (
                    terminal.outcome.status.value,
                    terminal_payload,
                    delta_payload,
                    updated.version,
                    intent.key.run_id,
                    intent.key.action_id,
                ),
            )
            if result.rowcount != 1:
                raise StateError("terminal record conflict")
            result = self._db.execute(
                "UPDATE state_snapshots SET version = ?, payload = ? "
                "WHERE scope = ? AND version = ?",
                (updated.version, state_payload, scope_key(intent.scope), snapshot.version),
            )
            if result.rowcount != 1:
                raise StateError("state version conflict")
            return updated

    def _read_reconciliation(
        self, intent: DispatchIntent, terminal: TerminalRecord | None
    ) -> ReconciliationRecord | None:
        row = self._db.execute(
            "SELECT evidence_id, payload, state_version FROM reconciliation_records "
            "WHERE run_id = ? AND action_id = ?",
            (intent.key.run_id, intent.key.action_id),
        ).fetchone()
        if row is None:
            return None
        if terminal is None:
            raise StateError("reconciliation without terminal")
        record = decode_reconciliation(row[1])
        initial = StateSnapshot(intent.scope, intent.expected_version)
        updated = apply_reconciliation(initial, intent, terminal, record)
        if (
            row[0] != record.evidence_id
            or row[2] != updated.version
            or self._load(intent.scope).version < updated.version
        ):
            raise StateError("invalid stored reconciliation")
        return record

    def read_reconciliation(self, key: ActionKey) -> ReconciliationRecord | None:
        with self._transaction():
            intent, _, terminal = self._stored_intent(key)
            return self._read_reconciliation(intent, terminal)

    def _unresolved(self, scope: StateScope) -> tuple[DispatchIntent, ...]:
        rows = self._db.execute(
            "SELECT run_id, action_id FROM action_records "
            "WHERE scope = ? AND status IN ('PENDING','UNKNOWN') ORDER BY sequence",
            (scope_key(scope),),
        ).fetchall()
        intents = []
        for run, action in rows:
            intent, status, terminal = self._stored_intent(ActionKey(run, action))
            if intent.scope != scope:
                raise StateError("unresolved intent mismatch")
            if status == ExecutionStatus.UNKNOWN.value and terminal is None:
                raise StateError("missing unknown terminal")
            if self._read_reconciliation(intent, terminal) is None:
                intents.append(intent)
        if len(intents) > 1:
            raise StateError("multiple unresolved intents")
        return tuple(intents)

    def unresolved(self, scope: StateScope) -> tuple[DispatchIntent, ...]:
        with self._transaction():
            return self._unresolved(scope)

    def reconcile(self, record: ReconciliationRecord) -> StateSnapshot:
        """Atomically append reviewed evidence and update state, preserving UNKNOWN."""
        with self._transaction():
            intent, status, terminal = self._stored_intent(record.terminal.key)
            if status != ExecutionStatus.UNKNOWN.value or terminal is None:
                raise StateError("reconciliation requires historical UNKNOWN")
            if self._unresolved(intent.scope) != (intent,):
                raise StateError("reconciliation not current")
            snapshot = self._load(intent.scope)
            updated = apply_reconciliation(snapshot, intent, terminal, record)
            payload = encode_reconciliation(record)
            state_payload = encode_snapshot(updated)
            if (
                decode_reconciliation(payload) != record
                or decode_snapshot(state_payload) != updated
            ):
                raise StateError("invalid reconciliation encoding")
            self._db.execute(
                "INSERT INTO reconciliation_records(run_id, action_id, evidence_id, payload, "
                "state_version) VALUES(?, ?, ?, ?, ?)",
                (
                    intent.key.run_id,
                    intent.key.action_id,
                    record.evidence_id,
                    payload,
                    updated.version,
                ),
            )
            result = self._db.execute(
                "UPDATE state_snapshots SET version = ?, payload = ? "
                "WHERE scope = ? AND version = ?",
                (updated.version, state_payload, scope_key(intent.scope), snapshot.version),
            )
            if result.rowcount != 1:
                raise StateError("reconciliation state version conflict")
            return updated

    def recover(self, scope: StateScope, observed_at: datetime) -> tuple[DispatchIntent, ...]:
        """Conservative restart recovery; requires exclusive trusted serial ownership."""
        with self._transaction():
            snapshot = self._load(scope)
            intents = self._unresolved(scope)
            for intent in intents:
                _, status, terminal = self._stored_intent(intent.key)
                if intent.scope != scope or intent.expected_version != snapshot.version:
                    raise StateError("recovery state mismatch")
                if status == ExecutionStatus.UNKNOWN.value:
                    if terminal is None:
                        raise StateError("missing unknown terminal")
                elif status == "PENDING":
                    outcome = ExecutionOutcome(
                        intent.context, ExecutionStatus.UNKNOWN, EvidenceLevel.NONE, None
                    )
                    recovered = TerminalRecord(intent.key, outcome, observed_at)
                    delta = StateDelta()
                    if apply_terminal(snapshot, intent, recovered, delta) != snapshot:
                        raise StateError("recovery cannot advance state")
                    payload = encode_terminal(recovered)
                    if decode_terminal(payload) != recovered:
                        raise StateError("invalid recovery encoding")
                    result = self._db.execute(
                        "UPDATE action_records SET status = 'UNKNOWN', terminal = ?, "
                        "delta = ?, state_version = ? "
                        "WHERE run_id = ? AND action_id = ? AND status = 'PENDING'",
                        (
                            payload,
                            encode_delta(delta),
                            snapshot.version,
                            intent.key.run_id,
                            intent.key.action_id,
                        ),
                    )
                    if result.rowcount != 1:
                        raise StateError("recovery record conflict")
                else:
                    raise StateError("unexpected recovery status")
            return intents

    def read_terminal(self, key: ActionKey) -> TerminalRecord | None:
        """Read an existing action's terminal evidence; pending returns None."""
        with self._transaction():
            _, _, terminal = self._stored_intent(key)
            return terminal
