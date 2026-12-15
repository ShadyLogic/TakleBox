"""Local SQLite state adapter; serial trusted callers and bounded typed records only."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from taklebox._state_codec import (
    decode_delta,
    decode_intent,
    decode_snapshot,
    decode_terminal,
    encode_delta,
    encode_intent,
    encode_snapshot,
    encode_terminal,
    scope_key,
)
from taklebox.core.contracts import EvidenceLevel, ExecutionOutcome, ExecutionStatus
from taklebox.core.state import (
    ActionKey,
    DispatchIntent,
    StateDelta,
    StateError,
    StateScope,
    StateSnapshot,
    TerminalRecord,
    apply_terminal,
)

SQLITE_SCHEMA_VERSION = 1

_SCHEMA = {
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


class SQLiteStateStore:
    """File-backed state/intent port, not a credential vault or tamper-proof ledger."""

    def __init__(self, path: Path) -> None:
        try:
            existing = path.exists()
            self._db = sqlite3.connect(path, timeout=0.25, isolation_level=None)
        except Exception:
            raise StateError("state store unavailable") from None
        try:
            if existing:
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
                    self._db.execute("PRAGMA user_version = 1")
            self._validate_schema()
            if self._db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise StateError("state store integrity check failed")
            if self._db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise StateError("state store foreign key check failed")
        except Exception:
            self._db.close()
            raise StateError("state store initialization failed") from None

    def _validate_schema(self) -> None:
        if self._db.execute("PRAGMA user_version").fetchone() != (SQLITE_SCHEMA_VERSION,):
            raise StateError("unsupported state store schema version")
        rows = self._db.execute(
            "SELECT name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
        ).fetchall()
        actual = {name: " ".join(sql.split()) for name, sql in rows}
        expected = {name: " ".join(sql.split()) for name, sql in _SCHEMA.items()}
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
            unresolved = self._db.execute(
                "SELECT 1 FROM action_records WHERE scope = ? AND status IN ('PENDING','UNKNOWN')",
                (key,),
            ).fetchone()
            if unresolved is not None:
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

    def unresolved(self, scope: StateScope) -> tuple[DispatchIntent, ...]:
        with self._transaction():
            rows = self._db.execute(
                "SELECT run_id, action_id FROM action_records "
                "WHERE scope = ? AND status IN ('PENDING','UNKNOWN') ORDER BY sequence",
                (scope_key(scope),),
            ).fetchall()
            intents = []
            for run, action in rows:
                intent, status, terminal = self._stored_intent(ActionKey(run, action))
                unknown_without_terminal = (
                    status == ExecutionStatus.UNKNOWN.value and terminal is None
                )
                if intent.scope != scope or unknown_without_terminal:
                    raise StateError("unresolved intent mismatch")
                intents.append(intent)
            return tuple(intents)

    def recover(self, scope: StateScope, observed_at: datetime) -> tuple[DispatchIntent, ...]:
        """Conservative restart recovery; requires exclusive trusted serial ownership."""
        with self._transaction():
            snapshot = self._load(scope)
            rows = self._db.execute(
                "SELECT run_id, action_id FROM action_records "
                "WHERE scope = ? AND status IN ('PENDING','UNKNOWN') ORDER BY sequence",
                (scope_key(scope),),
            ).fetchall()
            intents = []
            for run, action in rows:
                intent, status, terminal = self._stored_intent(ActionKey(run, action))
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
                        (payload, encode_delta(delta), snapshot.version, run, action),
                    )
                    if result.rowcount != 1:
                        raise StateError("recovery record conflict")
                else:
                    raise StateError("unexpected recovery status")
                intents.append(intent)
            return tuple(intents)

    def read_terminal(self, key: ActionKey) -> TerminalRecord | None:
        """Read an existing action's terminal evidence; pending returns None."""
        with self._transaction():
            _, _, terminal = self._stored_intent(key)
            return terminal
