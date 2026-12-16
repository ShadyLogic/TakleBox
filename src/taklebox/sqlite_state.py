"""Local SQLite state adapter; serial trusted callers and bounded typed records only."""

import sqlite3
import stat
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from taklebox._export_codec import encode_export
from taklebox._ledger_codec import decode_event, encode_event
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
from taklebox.core.ledger import (
    MAX_EVENT_BYTES,
    MAX_EVENT_COUNT,
    MAX_EXPORT_BYTES,
    MAX_QUERY_PAGE,
    ActionBinding,
    EventKind,
    EventReason,
    LedgerEvent,
    OutcomeEvidence,
    check_identity,
)
from taklebox.core.ledger_lifecycle import validate_lifecycle
from taklebox.core.policy import EffectiveAction
from taklebox.core.run_evidence import ActionEvidence, RunEvidence, validate_evidence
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
MAX_INSPECTION_BYTES = 64 * 1024 * 1024

# Invocation, classification, commit, stop and later reconciliation.
_TERMINAL_RESERVE = 5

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


# Legacy action rows are never synthesized into ledger events.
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

    def __init__(self, path: Path, *, read_only: bool = False, existing_only: bool = False) -> None:
        self._read_only = read_only
        if read_only and existing_only:
            raise StateError("conflicting state store modes")
        if read_only:
            self._init_read_only(path)
            return
        if existing_only:
            self._init_existing_write(path)
            return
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

    def _init_read_only(self, path: Path) -> None:
        """Open an existing quiescent v3 file without migration or recovery."""
        try:
            identity = _inspection_source(path)
            self._db = sqlite3.connect(
                path.absolute().as_uri() + "?mode=ro",
                uri=True,
                timeout=0.25,
                isolation_level=None,
            )
        except Exception:
            raise StateError("inspection source unavailable") from None
        try:
            self._db.execute("PRAGMA query_only = ON")
            self._db.execute("PRAGMA trusted_schema = OFF")
            self._db.execute("PRAGMA temp_store = MEMORY")
            if self._db.execute("PRAGMA query_only").fetchone() != (1,):
                raise StateError("inspection is not read only")
            if self._db.execute("PRAGMA journal_mode").fetchone() != ("delete",):
                raise StateError("inspection requires DELETE journal mode")
            pages = self._db.execute("PRAGMA page_count").fetchone()[0]
            page_size = self._db.execute("PRAGMA page_size").fetchone()[0]
            if pages * page_size != identity[2]:
                raise StateError("inspection database size mismatch")
            self._validate_schema()
            self._validate_integrity()
            if _inspection_source(path) != identity:
                raise StateError("inspection source changed")
        except Exception:
            self._db.close()
            raise StateError("inspection initialization failed") from None

    def _init_existing_write(self, path: Path) -> None:
        """Open only a closed v3 file; no create, migration or journal conversion."""
        try:
            identity = _inspection_source(path)
            self._db = sqlite3.connect(
                path.absolute().as_uri() + "?mode=rw",
                uri=True,
                timeout=0.25,
                isolation_level=None,
            )
        except Exception:
            raise StateError("recovery source unavailable") from None
        try:
            self._db.execute("PRAGMA trusted_schema = OFF")
            self._db.execute("PRAGMA temp_store = MEMORY")
            self._db.execute("PRAGMA foreign_keys = ON")
            self._db.execute("PRAGMA synchronous = FULL")
            for pragma, expected in (
                ("trusted_schema", (0,)),
                ("temp_store", (2,)),
                ("foreign_keys", (1,)),
                ("synchronous", (2,)),
                ("journal_mode", ("delete",)),
            ):
                if self._db.execute(f"PRAGMA {pragma}").fetchone() != expected:
                    raise StateError("required recovery settings unavailable")
            pages = self._db.execute("PRAGMA page_count").fetchone()[0]
            page_size = self._db.execute("PRAGMA page_size").fetchone()[0]
            if pages * page_size != identity[2]:
                raise StateError("recovery database size mismatch")
            self._validate_schema()
            self._validate_integrity()
            if _inspection_source(path) != identity:
                raise StateError("recovery source changed")
        except Exception:
            self._db.close()
            raise StateError("recovery initialization failed") from None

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
                self._db.execute("BEGIN" if self._read_only else "BEGIN IMMEDIATE")
                yield
        except StateError:
            raise
        except Exception:
            raise StateError("state store operation failed") from None

    def _validate_backup_records(self, max_rows: int) -> None:
        """Validate a private staged v3 copy, never recover or dispatch."""
        with self._transaction():
            for table in (
                "state_snapshots",
                "action_records",
                "reconciliation_records",
                "ledger_runs",
                "ledger_events",
            ):
                # Only fixed internal identifiers; no caller-supplied SQL.
                count = self._db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                if count > max_rows:
                    raise StateError("backup record count exceeds limit")
            if self._db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise StateError("backup integrity check failed")
            current: dict[StateScope, StateSnapshot] = {}
            for key, version, payload in self._db.execute(
                "SELECT scope, version, payload FROM state_snapshots ORDER BY scope"
            ):
                snapshot = decode_snapshot(payload)
                if scope_key(snapshot.scope) != key or snapshot.version != version:
                    raise StateError("backup snapshot mismatch")
                current[snapshot.scope] = snapshot
            baselines: dict[tuple[StateScope, int], StateSnapshot] = {}
            runs: list[tuple[StateScope, str]] = []
            for key, run_id, version, payload in self._db.execute(
                "SELECT scope, run_id, baseline_version, baseline FROM ledger_runs ORDER BY run_id"
            ):
                baseline = decode_snapshot(payload)
                if scope_key(baseline.scope) != key or baseline.version != version:
                    raise StateError("backup baseline mismatch")
                identity = (baseline.scope, version)
                if baselines.setdefault(identity, baseline) != baseline:
                    raise StateError("conflicting backup baselines")
                runs.append((baseline.scope, run_id))
            rebuilt: dict[StateScope, StateSnapshot] = {}
            blocked: set[StateScope] = set()

            def check_baseline(snapshot: StateSnapshot) -> None:
                identity = (snapshot.scope, snapshot.version)
                baseline = baselines.pop(identity, None)
                if baseline is not None and baseline != snapshot:
                    raise StateError("backup historical baseline mismatch")

            for run_id, action_id, payload in self._db.execute(
                "SELECT run_id, action_id, delta FROM action_records ORDER BY sequence"
            ):
                intent, _, terminal = self._stored_intent(ActionKey(run_id, action_id))
                scope = intent.scope
                if scope in blocked or scope not in current:
                    raise StateError("backup action after unresolved intent")
                snapshot = rebuilt.get(scope, StateSnapshot(scope))
                check_baseline(snapshot)
                if snapshot.version != intent.expected_version:
                    raise StateError("backup action version mismatch")
                review = self._read_reconciliation(intent, terminal)
                if terminal is None:
                    blocked.add(scope)
                else:
                    snapshot = apply_terminal(snapshot, intent, terminal, decode_delta(payload))
                    if review is not None:
                        snapshot = apply_reconciliation(snapshot, intent, terminal, review)
                    elif terminal.outcome.status == ExecutionStatus.UNKNOWN:
                        blocked.add(scope)
                rebuilt[scope] = snapshot
                check_baseline(snapshot)
            for scope, _ in runs:
                check_baseline(rebuilt.get(scope, StateSnapshot(scope)))
            if rebuilt != current or baselines:
                raise StateError("backup reconstructed state mismatch")
        # Each export validates cross-links, lifecycle and action evidence in a
        # separate bounded transaction. The staged copy has a single owner.
        for scope, run_id in runs:
            self.export_ledger_run(scope, run_id)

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

    def start_ledger_run(self, event: LedgerEvent) -> StateSnapshot:
        """Capture current scoped baseline and first event in one transaction."""
        with self._transaction():
            if event.kind != EventKind.RUN_STARTED or event.sequence != 1:
                raise StateError("invalid ledger run start")
            if self._unresolved(event.scope):
                raise StateError("unresolved dispatch intent")
            existing = self._db.execute(
                "SELECT 1 FROM action_records WHERE run_id = ? LIMIT 1",
                (event.run_id,),
            ).fetchone()
            if existing is not None:
                raise StateError("legacy run identity already used")
            baseline = self._load(event.scope)
            payload = encode_snapshot(baseline)
            if decode_snapshot(payload) != baseline:
                raise StateError("invalid ledger baseline")
            self._db.execute(
                "INSERT INTO ledger_runs(scope, run_id, baseline_version, baseline) "
                "VALUES(?, ?, ?, ?)",
                (scope_key(event.scope), event.run_id, baseline.version, payload),
            )
            self._append_ledger(event.scope, event.run_id, (event,))
            return baseline

    def _ledger_history(
        self,
        scope: StateScope,
        run_id: str,
        *,
        allow_empty: bool = False,
    ) -> tuple[StateSnapshot, tuple[LedgerEvent, ...], int]:
        """Read and validate a bounded exact-scope history inside the caller's transaction."""
        check_identity(run_id)
        for value in (scope.agent_id, scope.server_id, scope.destination):
            check_identity(value)
        key = scope_key(scope)
        row = self._db.execute(
            "SELECT baseline_version, baseline FROM ledger_runs WHERE scope = ? AND run_id = ?",
            (key, run_id),
        ).fetchone()
        if row is None:
            raise StateError("ledger run unavailable")
        baseline = decode_snapshot(row[1])
        if (
            baseline.scope != scope
            or baseline.version != row[0]
            or encode_snapshot(baseline) != row[1]
        ):
            raise StateError("invalid ledger baseline")
        size = len(row[1])
        events: list[LedgerEvent] = []
        rows = self._db.execute(
            "SELECT sequence, payload FROM ledger_events "
            "WHERE scope = ? AND run_id = ? ORDER BY sequence LIMIT ?",
            (key, run_id, MAX_EVENT_COUNT + 1),
        )
        for sequence, payload in rows:
            size += len(payload)
            if size > MAX_EXPORT_BYTES or len(events) >= MAX_EVENT_COUNT:
                raise StateError("ledger history exceeds limit")
            event = decode_event(payload)
            if event.sequence != sequence:
                raise StateError("ledger row identity mismatch")
            events.append(event)
        history = tuple(events)
        if history:
            validate_lifecycle(
                history,
                scope=scope,
                run_id=run_id,
                baseline_version=baseline.version,
            )
        elif not allow_empty:
            raise StateError("missing ledger run start")
        return baseline, history, size

    def _append_ledger(
        self,
        scope: StateScope,
        run_id: str,
        events: tuple[LedgerEvent, ...],
    ) -> None:
        """Internal append primitive; caller owns the transaction and state grouping."""
        if not isinstance(events, tuple) or not 1 <= len(events) <= MAX_QUERY_PAGE:
            raise StateError("invalid ledger append batch")
        baseline, history, size = self._ledger_history(scope, run_id, allow_empty=True)
        if len(history) + len(events) > MAX_EVENT_COUNT:
            raise StateError("ledger event limit exceeded")
        validate_lifecycle(
            history + events,
            scope=scope,
            run_id=run_id,
            baseline_version=baseline.version,
        )
        encoded: list[tuple[str, str, int, str]] = []
        for event in events:
            payload = encode_event(event)
            size += len(payload)
            if size > MAX_EXPORT_BYTES or decode_event(payload) != event:
                raise StateError("invalid ledger append payload or size")
            encoded.append((scope_key(scope), run_id, event.sequence, payload))
        self._db.executemany(
            "INSERT INTO ledger_events(scope, run_id, sequence, payload) VALUES(?, ?, ?, ?)",
            encoded,
        )

    def append_ledger_events(
        self,
        scope: StateScope,
        run_id: str,
        events: tuple[LedgerEvent, ...],
    ) -> None:
        """Append pre-dispatch evidence only; effect-bearing operations require atomic ports."""
        with self._transaction():
            if not isinstance(events, tuple) or not 1 <= len(events) <= MAX_QUERY_PAGE:
                raise StateError("invalid ledger append batch")
            allowed = {
                EventKind.PROPOSED,
                EventKind.VALIDATED,
                EventKind.REFUSED,
                EventKind.POLICY_ALLOWED,
                EventKind.POLICY_DENIED,
                EventKind.APPROVAL_REQUIRED,
                EventKind.APPROVAL_GRANTED,
                EventKind.APPROVAL_DENIED,
                EventKind.APPROVAL_CONSUMED,
                EventKind.PROVIDER_FAILED,
                EventKind.BATCH_REFUSED,
                EventKind.RUN_STOPPED,
            }
            for event in events:
                if not isinstance(event, LedgerEvent) or event.kind not in allowed:
                    raise StateError("ledger event requires atomic state operation")
            baseline, history, _ = self._ledger_history(scope, run_id)
            progress = validate_lifecycle(
                history,
                scope=scope,
                run_id=run_id,
                baseline_version=baseline.version,
            )
            if self._unresolved(scope) or self._load(scope).version != progress.state_version:
                raise StateError("ledger state no longer current")
            self._append_ledger(scope, run_id, events)

    def read_ledger_baseline(self, scope: StateScope, run_id: str) -> StateSnapshot:
        """Historical baseline, not a current grant or proof of prior ledger coverage."""
        with self._transaction():
            baseline, _, _ = self._ledger_history(scope, run_id)
            return baseline

    def query_ledger_events(
        self,
        scope: StateScope,
        run_id: str,
        *,
        after: int = 0,
        limit: int = MAX_QUERY_PAGE,
    ) -> tuple[LedgerEvent, ...]:
        """Read validated events in sequence order after an exclusive cursor."""
        with self._transaction():
            if (
                type(after) is not int
                or not 0 <= after <= MAX_EVENT_COUNT
                or type(limit) is not int
                or not 1 <= limit <= MAX_QUERY_PAGE
            ):
                raise StateError("invalid ledger query bounds")
            _, history, _ = self._ledger_history(scope, run_id)
            if after > len(history):
                raise StateError("ledger cursor outside history")
            return history[after : after + limit]

    def export_ledger_run(self, scope: StateScope, run_id: str) -> str:
        """Read one bounded historical run in a single transaction, without recovery."""
        with self._transaction():
            baseline, history, size = self._ledger_history(scope, run_id)
            actions: list[ActionEvidence] = []
            rows = self._db.execute(
                "SELECT action_id, scope, length(CAST(intent AS BLOB)), "
                "coalesce(length(CAST(terminal AS BLOB)), 0), "
                "coalesce(length(CAST(delta AS BLOB)), 0) FROM action_records WHERE run_id = ? "
                "ORDER BY sequence LIMIT ?",
                (run_id, MAX_EVENT_COUNT + 1),
            )
            for action_id, stored_scope, intent_size, terminal_size, delta_size in rows:
                size += intent_size + terminal_size + delta_size
                if (
                    len(actions) >= MAX_EVENT_COUNT
                    or size > MAX_EXPORT_BYTES
                    or stored_scope != scope_key(scope)
                ):
                    raise StateError("invalid exported action scope or size")
                intent, _, terminal = self._stored_intent(ActionKey(run_id, action_id))
                row = self._db.execute(
                    "SELECT delta FROM action_records WHERE run_id = ? AND action_id = ?",
                    (run_id, action_id),
                ).fetchone()
                delta = None if row[0] is None else decode_delta(row[0])
                review = self._db.execute(
                    "SELECT evidence_id, state_version, length(CAST(payload AS BLOB)) "
                    "FROM reconciliation_records WHERE run_id = ? AND action_id = ?",
                    (run_id, action_id),
                ).fetchone()
                record = None
                if review is not None:
                    size += review[2]
                    if size > MAX_EXPORT_BYTES or terminal is None:
                        raise StateError("invalid exported reconciliation size")
                    payload = self._db.execute(
                        "SELECT payload FROM reconciliation_records "
                        "WHERE run_id = ? AND action_id = ?",
                        (run_id, action_id),
                    ).fetchone()[0]
                    record = decode_reconciliation(payload)
                    if (
                        record.evidence_id != review[0]
                        or record.expected_version + int(not record.delta.empty) != review[1]
                    ):
                        raise StateError("exported reconciliation row mismatch")
                actions.append(ActionEvidence(intent, terminal, delta, record))
            evidence = RunEvidence(run_id, baseline, history, tuple(actions))
            historical = validate_evidence(evidence)
            current = self._load(scope)
            if current.version < historical.version or (
                current.version == historical.version and current != historical
            ):
                raise StateError("exported snapshot mismatch")
            return encode_export(evidence)

    def _is_ledger_run(self, run_id: str) -> bool:
        row = self._db.execute(
            "SELECT 1 FROM ledger_runs WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        return row is not None

    def begin(self, intent: DispatchIntent) -> None:
        with self._transaction():
            if self._is_ledger_run(intent.key.run_id):
                raise StateError("ledger run requires atomic intent operation")
            self._begin(intent)

    def _begin(self, intent: DispatchIntent) -> None:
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

    def begin_ledger(
        self,
        intent: DispatchIntent,
        action: EffectiveAction,
        event: LedgerEvent,
    ) -> None:
        """Persist the exact dispatch intent and reserve terminal evidence capacity."""
        with self._transaction():
            scope = intent.scope
            run_id = intent.key.run_id
            baseline, history, size = self._ledger_history(scope, run_id)
            binding = ActionBinding.from_action(action)
            snapshot = self._load(scope)
            if (
                event.kind != EventKind.DISPATCH_INTENT
                or event.binding != binding
                or event.observed_at != intent.created_at
                or intent.key != ActionKey(binding.run_id, binding.action_id)
                or intent.scope != binding.scope
                or intent.action_scope != action.scope
                or intent.ref != action.ref
                or intent.call_id != action.call_id
                or intent.action_digest != binding.action_digest
                or intent.effect != action.effect
                or intent.expected_version != binding.state_version
                or snapshot.version != intent.expected_version
                or not snapshot.contains_references(action.secret_references)
            ):
                raise StateError("ledger intent binding mismatch")
            progress = validate_lifecycle(
                history,
                scope=scope,
                run_id=run_id,
                baseline_version=baseline.version,
            )
            if progress.state_version != snapshot.version:
                raise StateError("ledger state no longer current")
            previous = history[-1]
            if previous.kind == EventKind.APPROVAL_CONSUMED:
                if intent.approver_id != previous.reviewer_id:
                    raise StateError("ledger approval mismatch")
            elif (
                previous.kind != EventKind.POLICY_ALLOWED
                or intent.approver_id is not None
                or action.secret_references
            ):
                raise StateError("ledger approval mismatch")
            reserved_count = len(history) + 1 + _TERMINAL_RESERVE
            reserved_bytes = size + len(encode_event(event)) + _TERMINAL_RESERVE * MAX_EVENT_BYTES
            if reserved_count > MAX_EVENT_COUNT or reserved_bytes > MAX_EXPORT_BYTES:
                raise StateError("ledger terminal capacity unavailable")
            self._begin(intent)
            self._append_ledger(scope, run_id, (event,))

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
            if self._is_ledger_run(intent.key.run_id):
                raise StateError("ledger run requires atomic terminal operation")
            return self._commit(intent, terminal, delta)

    def _commit(
        self, intent: DispatchIntent, terminal: TerminalRecord, delta: StateDelta
    ) -> StateSnapshot:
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
            "UPDATE state_snapshots SET version = ?, payload = ? WHERE scope = ? AND version = ?",
            (updated.version, state_payload, scope_key(intent.scope), snapshot.version),
        )
        if result.rowcount != 1:
            raise StateError("state version conflict")
        return updated

    def _check_ledger_intent(self, intent: DispatchIntent, source: LedgerEvent) -> None:
        binding = source.binding
        if (
            source.kind != EventKind.DISPATCH_INTENT
            or binding is None
            or binding.action_id != intent.key.action_id
            or binding.action_digest != intent.action_digest
            or binding.ref != intent.ref
            or binding.actor_id != intent.action_scope.actor_id
            or binding.snapshot_digest != intent.action_scope.snapshot_digest
            or binding.config_version != intent.action_scope.config_version
            or binding.policy_version != intent.action_scope.policy_version
            or binding.integration_version != intent.action_scope.integration_version
            or binding.state_version != intent.expected_version
            or binding.effect != intent.effect
            or source.observed_at != intent.created_at
        ):
            raise StateError("ledger dispatch intent mismatch")

    def commit_ledger(
        self,
        intent: DispatchIntent,
        terminal: TerminalRecord,
        delta: StateDelta,
        *,
        invoked_at: datetime | None = None,
    ) -> StateSnapshot:
        """Commit classified outcome, evidence and verified delta in one transaction."""
        with self._transaction():
            scope = intent.scope
            run_id = intent.key.run_id
            _, history, _ = self._ledger_history(scope, run_id)
            source = history[-1]
            self._check_ledger_intent(intent, source)
            outcome = terminal.outcome
            evidence = OutcomeEvidence(
                outcome.status,
                outcome.evidence,
                outcome.state_changed,
                outcome.cause,
            )
            events: list[LedgerEvent] = []
            sequence = source.sequence + 1
            if invoked_at is not None:
                if not intent.created_at <= invoked_at <= terminal.observed_at:
                    raise StateError("invalid invocation observation")
                events.append(
                    replace(
                        source,
                        sequence=sequence,
                        kind=EventKind.INVOCATION_OBSERVED,
                        observed_at=invoked_at,
                    )
                )
                sequence += 1
            classified = replace(
                source,
                sequence=sequence,
                kind=EventKind.RESULT_CLASSIFIED,
                observed_at=terminal.observed_at,
                outcome=evidence,
            )
            events.append(classified)
            events.append(
                replace(
                    classified,
                    sequence=sequence + 1,
                    kind=EventKind.COMMITTED,
                    source_sequence=sequence,
                )
            )
            if outcome.status != ExecutionStatus.SUCCESS:
                reason = {
                    ExecutionStatus.UNKNOWN: EventReason.UNCERTAIN,
                    ExecutionStatus.DENIED: EventReason.POLICY,
                    ExecutionStatus.INVALID: EventReason.INVALID,
                    ExecutionStatus.REJECTED: EventReason.REJECTED,
                    ExecutionStatus.TIMEOUT: EventReason.TIMEOUT,
                    ExecutionStatus.UNAVAILABLE: EventReason.UNAVAILABLE,
                }[outcome.status]
                events.append(
                    LedgerEvent(
                        scope,
                        run_id,
                        sequence + 2,
                        terminal.observed_at,
                        EventKind.RUN_STOPPED,
                        reason=reason,
                    )
                )
            updated = self._commit(intent, terminal, delta)
            self._append_ledger(scope, run_id, tuple(events))
            return updated

    def _ledger_unknown(
        self,
        intent: DispatchIntent,
        terminal: TerminalRecord,
        history: tuple[LedgerEvent, ...],
    ) -> LedgerEvent:
        dispatch = next(
            (
                event
                for event in history
                if event.kind == EventKind.DISPATCH_INTENT
                and event.binding is not None
                and event.binding.action_id == intent.key.action_id
            ),
            None,
        )
        if dispatch is None:
            raise StateError("ledger dispatch unavailable")
        self._check_ledger_intent(intent, dispatch)
        outcome = terminal.outcome
        evidence = OutcomeEvidence(
            outcome.status,
            outcome.evidence,
            outcome.state_changed,
            outcome.cause,
        )
        unknown = next(
            (
                event
                for event in history
                if event.attempt == dispatch.attempt
                and event.kind in (EventKind.COMMITTED, EventKind.RECOVERED_UNKNOWN)
                and event.outcome == evidence
            ),
            None,
        )
        if (
            unknown is None
            or outcome.status != ExecutionStatus.UNKNOWN
            or unknown.observed_at != terminal.observed_at
            or unknown.binding != dispatch.binding
        ):
            raise StateError("ledger unknown evidence mismatch")
        return unknown

    def _reconciled_event(
        self,
        intent: DispatchIntent,
        terminal: TerminalRecord,
        record: ReconciliationRecord,
        history: tuple[LedgerEvent, ...],
        sequence: int,
    ) -> LedgerEvent:
        source = self._ledger_unknown(intent, terminal, history)
        outcome = record.terminal.outcome
        correlation = next(
            (
                event.correlation_id
                for event in reversed(history)
                if event.attempt == source.attempt and event.correlation_id is not None
            ),
            None,
        )
        return LedgerEvent(
            intent.scope,
            intent.key.run_id,
            sequence,
            record.reviewed_at,
            EventKind.RECONCILED,
            attempt=source.attempt,
            correlation_id=correlation,
            binding=source.binding,
            reviewer_id=record.reviewer_id,
            outcome=OutcomeEvidence(
                outcome.status,
                outcome.evidence,
                outcome.state_changed,
                outcome.cause,
            ),
            source_sequence=source.sequence,
        )

    def _read_reconciliation(
        self, intent: DispatchIntent, terminal: TerminalRecord | None
    ) -> ReconciliationRecord | None:
        row = self._db.execute(
            "SELECT evidence_id, payload, state_version FROM reconciliation_records "
            "WHERE run_id = ? AND action_id = ?",
            (intent.key.run_id, intent.key.action_id),
        ).fetchone()
        if row is None:
            if self._is_ledger_run(intent.key.run_id):
                _, history, _ = self._ledger_history(intent.scope, intent.key.run_id)
                if terminal is None:
                    self._check_ledger_intent(intent, history[-1])
                elif terminal.outcome.status == ExecutionStatus.UNKNOWN:
                    source = self._ledger_unknown(intent, terminal, history)
                    if any(
                        event.kind == EventKind.RECONCILED
                        and event.source_sequence == source.sequence
                        for event in history
                    ):
                        raise StateError("missing ledger reconciliation record")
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
        if self._is_ledger_run(intent.key.run_id):
            _, history, _ = self._ledger_history(intent.scope, intent.key.run_id)
            source = self._ledger_unknown(intent, terminal, history)
            event = next(
                (
                    item
                    for item in history
                    if item.kind == EventKind.RECONCILED and item.source_sequence == source.sequence
                ),
                None,
            )
            if event is None:
                raise StateError("missing ledger reconciliation evidence")
            expected = self._reconciled_event(
                intent,
                terminal,
                record,
                history,
                event.sequence,
            )
            if event != expected:
                raise StateError("ledger reconciliation evidence mismatch")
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
            intent, _, _ = self._stored_intent(record.terminal.key)
            if self._is_ledger_run(intent.key.run_id):
                raise StateError("ledger run requires atomic reconciliation")
            return self._reconcile(record)

    def _reconcile(self, record: ReconciliationRecord) -> StateSnapshot:
        intent, status, terminal = self._stored_intent(record.terminal.key)
        if status != ExecutionStatus.UNKNOWN.value or terminal is None:
            raise StateError("reconciliation requires historical UNKNOWN")
        if self._unresolved(intent.scope) != (intent,):
            raise StateError("reconciliation not current")
        snapshot = self._load(intent.scope)
        updated = apply_reconciliation(snapshot, intent, terminal, record)
        payload = encode_reconciliation(record)
        state_payload = encode_snapshot(updated)
        if decode_reconciliation(payload) != record or decode_snapshot(state_payload) != updated:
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
            "UPDATE state_snapshots SET version = ?, payload = ? WHERE scope = ? AND version = ?",
            (updated.version, state_payload, scope_key(intent.scope), snapshot.version),
        )
        if result.rowcount != 1:
            raise StateError("reconciliation state version conflict")
        return updated

    def reconcile_ledger(self, record: ReconciliationRecord) -> StateSnapshot:
        """Bind reviewed evidence to original UNKNOWN in the same state transaction."""
        with self._transaction():
            return self._reconcile_ledger(record)

    def _reconcile_ledger(self, record: ReconciliationRecord) -> StateSnapshot:
        intent, status, terminal = self._stored_intent(record.terminal.key)
        if status != ExecutionStatus.UNKNOWN.value or terminal is None:
            raise StateError("reconciliation requires historical UNKNOWN")
        _, history, _ = self._ledger_history(intent.scope, intent.key.run_id)
        event = self._reconciled_event(
            intent,
            terminal,
            record,
            history,
            len(history) + 1,
        )
        updated = self._reconcile(record)
        self._append_ledger(intent.scope, intent.key.run_id, (event,))
        return updated

    def recover(self, scope: StateScope, observed_at: datetime) -> tuple[DispatchIntent, ...]:
        """Conservative restart recovery; requires exclusive trusted serial ownership."""
        with self._transaction():
            return self._recover(scope, observed_at, ledger=False)

    def recover_ledger(
        self,
        scope: StateScope,
        observed_at: datetime,
    ) -> tuple[DispatchIntent, ...]:
        """Recover ledger or legacy pending evidence without inventing legacy events."""
        with self._transaction():
            return self._recover(scope, observed_at, ledger=True)

    def _recover(
        self,
        scope: StateScope,
        observed_at: datetime,
        *,
        ledger: bool,
    ) -> tuple[DispatchIntent, ...]:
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
                ledger_owned = self._is_ledger_run(intent.key.run_id)
                if ledger_owned and not ledger:
                    raise StateError("ledger run requires atomic recovery")
                outcome = ExecutionOutcome(
                    intent.context, ExecutionStatus.UNKNOWN, EvidenceLevel.NONE, None
                )
                recovered = TerminalRecord(intent.key, outcome, observed_at)
                delta = StateDelta()
                if apply_terminal(snapshot, intent, recovered, delta) != snapshot:
                    raise StateError("recovery cannot advance state")
                if ledger_owned:
                    self._recover_ledger_intent(intent, recovered)
                else:
                    self._recover_legacy_intent(intent, recovered, snapshot, delta)
            else:
                raise StateError("unexpected recovery status")
        return intents

    def _recover_legacy_intent(
        self,
        intent: DispatchIntent,
        recovered: TerminalRecord,
        snapshot: StateSnapshot,
        delta: StateDelta,
    ) -> None:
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

    def _recover_ledger_intent(self, intent: DispatchIntent, terminal: TerminalRecord) -> None:
        scope = intent.scope
        run_id = intent.key.run_id
        _, history, _ = self._ledger_history(scope, run_id)
        source = history[-1]
        self._check_ledger_intent(intent, source)
        recovered = replace(
            source,
            sequence=source.sequence + 1,
            observed_at=terminal.observed_at,
            kind=EventKind.RECOVERED_UNKNOWN,
            reason=EventReason.UNCERTAIN,
            outcome=OutcomeEvidence(ExecutionStatus.UNKNOWN, EvidenceLevel.NONE, None),
            source_sequence=source.sequence,
        )
        stopped = LedgerEvent(
            scope,
            run_id,
            recovered.sequence + 1,
            terminal.observed_at,
            EventKind.RUN_STOPPED,
            reason=EventReason.UNCERTAIN,
        )
        self._commit(intent, terminal, StateDelta())
        self._append_ledger(scope, run_id, (recovered, stopped))

    def read_terminal(self, key: ActionKey) -> TerminalRecord | None:
        """Read an existing action's terminal evidence; pending returns None."""
        with self._transaction():
            _, _, terminal = self._stored_intent(key)
            return terminal


def _inspection_source(path: Path) -> tuple[int, int, int, int, int]:
    """Require a bounded closed DELETE-mode source in a trusted directory."""
    for suffix in ("-journal", "-wal", "-shm"):
        sidecar = Path(str(path) + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise StateError("inspection source has sidecar")
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not 100 <= info.st_size <= MAX_INSPECTION_BYTES:
        raise StateError("invalid inspection source")
    with path.open("rb") as source:
        header = source.read(100)
    # Refuse WAL-format files before SQLite opens them.
    if len(header) != 100 or header[:16] != b"SQLite format 3\x00":
        raise StateError("invalid inspection header")
    if header[18:20] != b"\x01\x01":
        raise StateError("inspection requires rollback journal format")
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def read_ledger_export(path: Path, scope: StateScope, run_id: str) -> str:
    """Inspect a closed local v3 source, never create, migrate or recover it."""
    try:
        identity = _inspection_source(path)
        with closing(SQLiteStateStore(path, read_only=True)) as store:
            encoded = store.export_ledger_run(scope, run_id)
        if _inspection_source(path) != identity:
            raise StateError("inspection source changed")
        return encoded
    except Exception:
        raise StateError("ledger inspection failed") from None


def recover_closed_ledger(
    path: Path,
    scope: StateScope,
    observed_at: datetime,
    expected_identity: tuple[int, int, int, int, int],
) -> tuple[int, int]:
    """Internal operator boundary after backup; caller excludes every other owner."""
    if _inspection_source(path) != expected_identity:
        raise StateError("recovery source changed")
    with closing(SQLiteStateStore(path, existing_only=True)) as store, store._transaction():
        if _inspection_source(path) != expected_identity:
            raise StateError("recovery source changed")
        key = scope_key(scope)
        exists = store._db.execute(
            "SELECT 1 FROM state_snapshots WHERE scope = ? "
            "UNION ALL SELECT 1 FROM ledger_runs WHERE scope = ? LIMIT 1",
            (key, key),
        ).fetchone()
        if exists is None:
            raise StateError("recovery scope unavailable")
        unresolved = store._unresolved(scope)
        pending = sum(store._stored_intent(intent.key)[1] == "PENDING" for intent in unresolved)
        recovered = store._recover(scope, observed_at, ledger=True)
        return pending, len(recovered)


def reconcile_closed_ledger(
    path: Path,
    record: ReconciliationRecord,
    expected_identity: tuple[int, int, int, int, int],
) -> int:
    """Apply reviewed ledger evidence after backup under exclusive ownership."""
    if _inspection_source(path) != expected_identity:
        raise StateError("reconciliation source changed")
    with closing(SQLiteStateStore(path, existing_only=True)) as store, store._transaction():
        if _inspection_source(path) != expected_identity:
            raise StateError("reconciliation source changed")
        updated = store._reconcile_ledger(record)
        if store._unresolved(record.scope):
            raise StateError("reconciliation scope remains blocked")
        return updated.version
