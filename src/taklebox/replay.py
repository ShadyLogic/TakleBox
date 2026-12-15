"""Offline replay and bounded deterministic audit reports from validated run exports."""

import hashlib
import json
from dataclasses import dataclass, field

from taklebox._export_codec import decode_export
from taklebox.core.contracts import ExecutionStatus
from taklebox.core.ledger import MAX_EXPORT_BYTES, EventKind
from taklebox.core.ledger_lifecycle import validate_lifecycle
from taklebox.core.run_evidence import RunEvidence, validate_evidence
from taklebox.core.state import StateError, StateSnapshot

REPORT_VERSION = 1
MAX_REPORT_BYTES = MAX_EXPORT_BYTES


@dataclass(frozen=True, slots=True)
class ReplayResult:
    """Historical data only; typed evidence is sensitive and not a display surface."""

    evidence: RunEvidence = field(repr=False)
    snapshot: StateSnapshot = field(repr=False)
    report: str


def _run_identity(evidence: RunEvidence) -> str:
    scope = evidence.baseline.scope
    identity = json.dumps(
        [scope.agent_id, scope.server_id, scope.destination, evidence.run_id],
        ensure_ascii=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(identity.encode("ascii")).hexdigest()


def _report(evidence: RunEvidence, snapshot: StateSnapshot) -> str:
    progress = validate_lifecycle(
        evidence.events,
        scope=evidence.baseline.scope,
        run_id=evidence.run_id,
        baseline_version=evidence.baseline.version,
    )
    counts = dict.fromkeys((kind.value for kind in EventKind), 0)
    rows: list[dict[str, object]] = []
    batch_count = 0
    batch_proposals = 0
    batch_refusals = 0
    terminal_refusals = 0
    historical_unknown = 0
    for event in evidence.events:
        kind = event.kind
        counts[kind.value] += 1
        if kind == EventKind.BATCH_REFUSED:
            assert event.batch_count is not None
            batch_count = event.batch_count
        elif batch_count and kind == EventKind.PROPOSED:
            batch_proposals += 1
        elif batch_count and kind == EventKind.REFUSED:
            batch_refusals += 1
        outcome = event.outcome
        row: dict[str, object] = {"sequence": event.sequence, "kind": kind.value}
        if event.attempt is not None:
            row["attempt_sequence"] = event.attempt
        if event.reason is not None:
            row["reason"] = event.reason.value
        if event.source_sequence is not None:
            row["source_sequence"] = event.source_sequence
        if event.batch_count is not None:
            row["batch_count"] = event.batch_count
        if event.reviewer_id is not None:
            row["reviewer_recorded"] = True
        if outcome is not None:
            row["status"] = outcome.status.value
            row["evidence"] = outcome.evidence.value
            row["state_changed"] = outcome.state_changed
            if outcome.cause is not None:
                row["cause"] = outcome.cause.value
            if kind in (EventKind.COMMITTED, EventKind.RECOVERED_UNKNOWN):
                if outcome.status == ExecutionStatus.UNKNOWN:
                    historical_unknown += 1
                if outcome.status in (ExecutionStatus.DENIED, ExecutionStatus.INVALID):
                    terminal_refusals += 1
        rows.append(row)
    if not 0 <= batch_refusals <= batch_proposals <= batch_count:
        raise StateError("invalid report batch")
    attempted = counts["proposed"] - batch_proposals + batch_count
    refused = (
        counts["refused"]
        - batch_refusals
        + batch_count
        + counts["policy_denied"]
        + counts["approval_denied"]
        + terminal_refusals
    )
    report = json.dumps(
        {
            "report_version": REPORT_VERSION,
            "scope_run_id": _run_identity(evidence),
            "event_id_definition": "scope_run_id plus sequence; source and attempt use same scope",
            "coverage": "stopped" if progress.stopped else "incomplete_prefix",
            "pre_ledger_history": "not_established_by_this_export",
            "baseline_state_version": evidence.baseline.version,
            "historical_state_version": snapshot.version,
            "current_state_equality": "not_established_by_offline_replay",
            "pending_attempt_sequence": progress.pending_attempt,
            "pending_intents": sum(action.terminal is None for action in evidence.actions),
            "unresolved_unknown_attempt_sequence": progress.unresolved_attempt,
            "historical_unknown_terminals": historical_unknown,
            "attempted": attempted,
            "refused": refused,
            "approved": counts["approval_granted"],
            "approval_consumed": counts["approval_consumed"],
            "dispatch_intents": counts["dispatch_intent"],
            "observed_local_invocations": counts["invocation_observed"],
            "classified": counts["result_classified"],
            "committed": counts["committed"],
            "recovered_unknown": counts["recovered_unknown"],
            "reviewed_reconciliations": counts["reconciled"],
            "batch_summary_members": batch_count,
            "batch_summary_only_refusals": batch_count - batch_refusals,
            "event_counts": counts,
            "definitions": {
                "attempted": "proposal records plus unenumerated batch members",
                "refused": "refusal events, batch members and committed denied/invalid, once",
                "approved": "recorded grants, not proof of consumption or dispatch",
                "observed_local_invocations": "recorded local invocations, not remote send proof",
                "committed": "original commit events, excluding recovery and review",
                "reviewed_reconciliations": "separate review; original UNKNOWN retained",
                "state_changed": "null means unknown, not false",
                "integrity": "checksum detects corruption, not authenticity",
                "reviewer_recorded": "identity retained only in typed source evidence",
            },
            "events": rows,
        },
        ensure_ascii=True,
        indent=2,
        allow_nan=False,
    )
    if len(report) > MAX_REPORT_BYTES:
        raise StateError("report exceeds byte limit")
    return report


def replay_export(encoded: str) -> ReplayResult:
    """Validate a bounded export and replay reducers; never resolve or dispatch."""
    evidence = decode_export(encoded)
    snapshot = validate_evidence(evidence)
    return ReplayResult(evidence, snapshot, _report(evidence, snapshot))
