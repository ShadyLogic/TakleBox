"""Synthetic capture boundary, projection and credential canary tests."""

import base64
import unittest
from dataclasses import replace
from urllib.parse import quote, quote_plus
from uuid import uuid4

from taklebox.core.capture import CaptureError, CapturePlan, sanitize_result, stage_capture
from taklebox.core.contracts import (
    EvidenceLevel,
    ExecutionOutcome,
    ExecutionStatus,
    JsonObject,
    OperationContext,
    RawToolResult,
    ToolRef,
)
from taklebox.core.credentials import CredentialError, SecretRef, SecretScope
from taklebox.core.policy import ActionEffect, ActionScope, EffectiveAction
from taklebox.core.secret_store import SecretValue
from taklebox.secret_store import InMemorySecretStore

SOURCE = ToolRef("alpha", "capture", "a" * 64)
TARGET = SecretScope("agent", ToolRef("alpha", "use", "b" * 64), "target", "managed")
SCOPE = ActionScope("actor", "agent", "run", "c" * 64, "cfg", "pol", "int", "state")
ACTION = EffectiveAction(
    SCOPE, "d" * 64, "action", "call", SOURCE, "target", JsonObject(), ActionEffect.MUTATION
)
CONTEXT = OperationContext("run", "call", 100)
OUTCOME = ExecutionOutcome(CONTEXT, ExecutionStatus.SUCCESS, EvidenceLevel.APPLICATION, True)
SCHEMA = JsonObject(
    '{"type":"object","properties":{"label":{"type":"string"},'
    '"count":{"type":"integer"}},"required":["label"]}'
)
PLAN = CapturePlan(SOURCE, "credential", TARGET, SCHEMA)


class FailingStore(InMemorySecretStore):
    def put(self, scope: SecretScope, value: SecretValue) -> SecretRef:
        super().put(scope, value)
        raise RuntimeError(value.value)


class CaptureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.value = SecretValue(f"synthetic-{uuid4().hex} é/+")
        self.store = InMemorySecretStore()
        self.raw = RawToolResult(
            CONTEXT,
            False,
            (JsonObject.from_mapping({"text": self.value.value}),),
            JsonObject.from_mapping(
                {
                    "credential": self.value.value,
                    "label": "fixture",
                    "count": 2,
                    "ignored": self.value.value,
                }
            ),
        )

    def test_capture_only_selected_data_and_exact_target(self) -> None:
        pending = stage_capture(PLAN, ACTION, CONTEXT, self.raw, OUTCOME, self.store)
        self.assertEqual(pending.reference.scope, TARGET)
        self.assertEqual(self.store.current(TARGET), pending.reference)
        self.assertEqual(self.store.resolve(TARGET, pending.reference), self.value)
        self.assertEqual(pending.selected, JsonObject('{"label":"fixture","count":2}'))
        self.assertNotIn(self.value.value, pending.selected.text)
        self.assertNotIn(self.value.value, repr(pending))
        self.assertNotIn(pending.reference.reference_id, repr(pending))
        with self.assertRaises(CaptureError):
            stage_capture(PLAN, ACTION, CONTEXT, self.raw, OUTCOME, self.store)
        self.assertEqual(self.store.current(TARGET), pending.reference)

    def test_wrong_source_scope_context_and_evidence_fail_closed(self) -> None:
        for action, raw, outcome in (
            (replace(ACTION, ref=replace(SOURCE, name="other")), self.raw, OUTCOME),
            (replace(ACTION, destination="other"), self.raw, OUTCOME),
            (replace(ACTION, scope=replace(SCOPE, agent_id="other")), self.raw, OUTCOME),
            (replace(ACTION, scope=replace(SCOPE, run_id="other")), self.raw, OUTCOME),
            (ACTION, replace(self.raw, context=replace(CONTEXT, correlation_id="other")), OUTCOME),
            (ACTION, replace(self.raw, is_error=True), OUTCOME),
            (
                ACTION,
                self.raw,
                ExecutionOutcome(CONTEXT, ExecutionStatus.SUCCESS, EvidenceLevel.PROTOCOL, None),
            ),
            (
                ACTION,
                self.raw,
                ExecutionOutcome(CONTEXT, ExecutionStatus.UNKNOWN, EvidenceLevel.APPLICATION, None),
            ),
            (ACTION, self.raw, replace(OUTCOME, context=replace(CONTEXT, correlation_id="other"))),
        ):
            with self.subTest(action=action, outcome=outcome):
                with self.assertRaises(CaptureError):
                    stage_capture(PLAN, action, CONTEXT, raw, outcome, self.store)
                with self.assertRaises(CredentialError):
                    self.store.current(TARGET)

    def test_missing_malformed_or_overlapping_fields(self) -> None:
        with self.assertRaises(CaptureError):
            replace(PLAN, source_field="label")
        with self.assertRaises(CaptureError):
            replace(PLAN, source_ref=replace(SOURCE, server_id="beta"))
        for structured in (
            None,
            JsonObject('{"label":"fixture"}'),
            JsonObject('{"credential":1,"label":"fixture"}'),
            JsonObject('{"credential":"","label":"fixture"}'),
            JsonObject.from_mapping({"credential": self.value.value, "label": []}),
            JsonObject.from_mapping({"credential": self.value.value}),
        ):
            with self.subTest(structured=structured):
                with self.assertRaises(CaptureError):
                    stage_capture(
                        PLAN,
                        ACTION,
                        CONTEXT,
                        replace(self.raw, structured=structured),
                        OUTCOME,
                        self.store,
                    )
                with self.assertRaises(CredentialError):
                    self.store.current(TARGET)

    def test_raw_and_encoded_echoes_denied_before_storage(self) -> None:
        value = self.value.value
        encoded = value.encode("utf-8")
        for echo in (
            value,
            quote(value, safe=""),
            quote_plus(value, safe=""),
            base64.b64encode(encoded).decode("ascii"),
            base64.urlsafe_b64encode(encoded).decode("ascii").rstrip("="),
            encoded.hex(),
            encoded.hex().upper(),
        ):
            with self.subTest():
                structured = JsonObject.from_mapping(
                    {"credential": value, "label": f"prefix {echo} suffix"}
                )
                raw = replace(self.raw, structured=structured)
                with self.assertRaises(CaptureError) as error:
                    stage_capture(PLAN, ACTION, CONTEXT, raw, OUTCOME, self.store)
                self.assertNotIn(echo, str(error.exception))
                with self.assertRaises(CredentialError):
                    self.store.current(TARGET)

    def test_known_values_and_bounded_typed_result(self) -> None:
        other = SecretValue(f"synthetic-{uuid4().hex}")
        structured = JsonObject.from_mapping({"label": other.value, "count": 1})
        with self.assertRaises(CaptureError):
            sanitize_result(structured, SCHEMA, known_values=(other,))
        raw = replace(
            self.raw,
            structured=JsonObject.from_mapping(
                {"credential": self.value.value, "label": other.value}
            ),
        )
        with self.assertRaises(CaptureError):
            stage_capture(PLAN, ACTION, CONTEXT, raw, OUTCOME, self.store, known_values=(other,))
        with self.assertRaises(CredentialError):
            self.store.current(TARGET)
        for invalid in (
            JsonObject('{"label":null}'),
            JsonObject('{"label":"fixture","count":true}'),
            JsonObject.from_mapping({"label": "fixture", "ignored": "x" * 65536}),
        ):
            with self.subTest():
                with self.assertRaises(CaptureError):
                    sanitize_result(invalid, SCHEMA)

    def test_backend_failure_reports_no_value_and_no_retry(self) -> None:
        store = FailingStore()
        with self.assertRaises(CaptureError) as error:
            stage_capture(PLAN, ACTION, CONTEXT, self.raw, OUTCOME, store)
        self.assertEqual(str(error.exception), "capture storage unconfirmed")
        self.assertNotIn(self.value.value, repr(error.exception))
        self.assertIsNone(error.exception.__context__)
        reference = store.current(TARGET)
        self.assertEqual(reference.generation, 1)
        self.assertEqual(store.resolve(TARGET, reference), self.value)
