"""Synthetic ledger contract and canonical codec checks."""

import json
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

from taklebox._ledger_codec import decode_event, encode_event
from taklebox.core.contracts import EvidenceLevel, ExecutionStatus, JsonObject, ToolRef
from taklebox.core.ledger import (
    MAX_EVENT_BYTES,
    MAX_EVENT_COUNT,
    MAX_METADATA_BYTES,
    ActionBinding,
    EventKind,
    EventReason,
    LedgerError,
    LedgerEvent,
    OutcomeEvidence,
)
from taklebox.core.policy import ActionEffect, ActionScope, EffectiveAction
from taklebox.core.state import StateScope

NOW = datetime(2026, 12, 15, tzinfo=UTC)
SCOPE = StateScope("agent", "server", "target")
START = LedgerEvent(SCOPE, "run", 1, NOW, EventKind.RUN_STARTED)
PROPOSAL = replace(START, sequence=2, kind=EventKind.PROPOSED, attempt=2)
CANARY = "synthetic-not-a-real-secret-4fbc"
ACTION = EffectiveAction(
    ActionScope("actor", "agent", "run", "a" * 64, "cfg", "pol", "int", "0"),
    "b" * 64,
    "action:1",
    "untrusted-call",
    ToolRef("server", "tool", "c" * 64),
    "target",
    JsonObject.from_mapping({"argument": CANARY}),
    ActionEffect.READ_ONLY,
)
BINDING = ActionBinding.from_action(ACTION)
VALIDATED = replace(
    PROPOSAL,
    sequence=3,
    kind=EventKind.VALIDATED,
    binding=BINDING,
)
SUCCESS = OutcomeEvidence(ExecutionStatus.SUCCESS, EvidenceLevel.APPLICATION, True)


class LedgerTests(unittest.TestCase):
    def test_roundtrip_and_minimal_projection(self) -> None:
        for event in (
            START,
            PROPOSAL,
            VALIDATED,
            replace(VALIDATED, sequence=4, kind=EventKind.APPROVAL_GRANTED, reviewer_id="reviewer"),
            replace(
                VALIDATED,
                sequence=5,
                kind=EventKind.APPROVAL_CONSUMED,
                reviewer_id="reviewer",
                source_sequence=4,
            ),
            replace(VALIDATED, sequence=8, kind=EventKind.RESULT_CLASSIFIED, outcome=SUCCESS),
            replace(
                VALIDATED, sequence=9, kind=EventKind.COMMITTED, outcome=SUCCESS, source_sequence=8
            ),
            replace(
                START,
                sequence=2,
                kind=EventKind.BATCH_REFUSED,
                reason=EventReason.LIMIT,
                batch_count=100,
            ),
            replace(PROPOSAL, sequence=3, kind=EventKind.REFUSED, reason=EventReason.INVALID),
            replace(
                VALIDATED,
                sequence=10,
                kind=EventKind.RECOVERED_UNKNOWN,
                outcome=OutcomeEvidence(ExecutionStatus.UNKNOWN, EvidenceLevel.NONE, None),
                reason=EventReason.UNCERTAIN,
                source_sequence=6,
            ),
            replace(
                VALIDATED,
                sequence=11,
                kind=EventKind.RECONCILED,
                outcome=SUCCESS,
                source_sequence=10,
                reviewer_id="reviewer",
            ),
        ):
            with self.subTest(kind=event.kind):
                text = encode_event(event)
                self.assertEqual(decode_event(text), event)
                self.assertEqual(encode_event(decode_event(text)), text)
                self.assertNotIn(CANARY, text)
                self.assertNotIn(CANARY, repr(event))
                self.assertNotIn("untrusted-call", text)
        self.assertEqual(BINDING.action_digest, ACTION.digest())

    def test_structural_rejections(self) -> None:
        for changes in (
            {"version": 2},
            {"version": True},
            {"sequence": MAX_EVENT_COUNT + 1},
            {"sequence": 1},
            {"attempt": 3},
            {"attempt": None},
            {"scope": StateScope("agent", "different", "target")},
            {"scope": StateScope("different", "server", "target")},
            {"scope": StateScope("agent", "server", "different")},
            {"run_id": "different"},
            {"observed_at": NOW.astimezone(timezone(timedelta(hours=1)))},
            {"observed_at": NOW.replace(tzinfo=None)},
            {"run_id": "é" * MAX_METADATA_BYTES},
            {"correlation_id": "\n"},
            {"reason": EventReason.INVALID},
            {"reviewer_id": "reviewer"},
            {"binding": None},
            {"source_sequence": 2},
            {"batch_count": 1},
            {"outcome": SUCCESS},
            {"kind": EventKind.COMMITTED, "outcome": SUCCESS, "source_sequence": 3},
            {"kind": EventKind.APPROVAL_GRANTED},
        ):
            with self.subTest(changes=changes), self.assertRaises(LedgerError):
                replace(VALIDATED, **changes)

    def test_outcomes_never_invent_effect(self) -> None:
        for status, evidence, changed in (
            (ExecutionStatus.SUCCESS, EvidenceLevel.NONE, False),
            (ExecutionStatus.SUCCESS, EvidenceLevel.PROTOCOL, True),
            (ExecutionStatus.UNKNOWN, EvidenceLevel.APPLICATION, False),
            (ExecutionStatus.DENIED, EvidenceLevel.PROTOCOL, False),
            (ExecutionStatus.REJECTED, EvidenceLevel.NONE, False),
            (ExecutionStatus.TIMEOUT, EvidenceLevel.NONE, None),
        ):
            with self.subTest(status=status), self.assertRaises(LedgerError):
                OutcomeEvidence(status, evidence, changed)
        self.assertIsNone(
            OutcomeEvidence(ExecutionStatus.SUCCESS, EvidenceLevel.PROTOCOL, None).state_changed
        )

    def test_decoder_rejects_noncanonical_or_unbounded(self) -> None:
        text = encode_event(VALIDATED)
        fields = json.loads(text)
        for index, value in ((0, 2), (3, True), (5, CANARY), (8, {}), (9, CANARY)):
            bad = fields.copy()
            bad[index] = value
            with (
                self.subTest(index=index),
                self.assertRaisesRegex(LedgerError, "^invalid ledger record$"),
            ):
                decode_event(json.dumps(bad, separators=(",", ":")))
        for bad_text in (
            text + " ",
            "{}",
            "[NaN]",
            "[" * 2000 + "]" * 2000,
            "x" * (MAX_EVENT_BYTES + 1),
            text[:-1],
        ):
            with self.assertRaises(LedgerError):
                decode_event(bad_text)

    def test_utf8_metadata_limit(self) -> None:
        event = replace(START, run_id="é" * (MAX_METADATA_BYTES // 2))
        self.assertEqual(decode_event(encode_event(event)), event)
        with self.assertRaises(LedgerError):
            replace(event, run_id=event.run_id + "é")
        with self.assertRaises(LedgerError):
            replace(event, run_id="\ud800")
