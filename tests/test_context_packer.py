"""Pure deterministic context assembly and state projection regressions."""

import unittest
from dataclasses import replace

from taklebox.core.context_packer import (
    MAX_CONTEXT_BYTES,
    MAX_HISTORY_PAIRS,
    ContextError,
    ContextPair,
    pack_context,
    project_verified_state,
)
from taklebox.core.contracts import (
    ExecutionStatus,
    InferenceRequest,
    JsonObject,
    Message,
    OperationContext,
    ProjectedTool,
    Role,
    ToolProposal,
    ToolRef,
)
from taklebox.core.credentials import SecretRef, SecretScope
from taklebox.core.engine import _context_size
from taklebox.core.state import (
    ActionKey,
    Fact,
    RecordedFact,
    RecordedReference,
    StateScope,
    StateSnapshot,
)

SCHEMA = JsonObject('{"type":"object","properties":{}}')
REF = ToolRef("fixture", "lookup", SCHEMA.digest())
TOOLS = (ProjectedTool("lookup", REF, SCHEMA, "fixture tool"),)
MANDATORY = (Message(Role.SYSTEM, "trusted identity"), Message(Role.USER, "objective"))
SCOPE = StateScope("agent", "fixture", "destination")


def pair(
    source: int,
    *,
    text: str = "fixture result",
    status: ExecutionStatus = ExecutionStatus.SUCCESS,
) -> ContextPair:
    call_id = f"call-{source}"
    proposal = ToolProposal(call_id, "lookup", JsonObject())
    return ContextPair(
        source,
        Message(Role.ASSISTANT, proposals=(proposal,)),
        Message(Role.TOOL, text, tool_call_id=call_id),
        status,
    )


def measure(history: tuple[ContextPair, ...]) -> int:
    messages = list(MANDATORY)
    for item in history:
        messages.extend((item.assistant, item.result))
    return _context_size(messages, TOOLS)


class ContextTests(unittest.TestCase):
    def test_exact_byte_boundary_and_unicode(self) -> None:
        history = (pair(1, text="café 🚀"),)
        exact = measure(history)
        packed = pack_context(MANDATORY, TOOLS, history, max_bytes=exact)
        self.assertEqual(packed.context_bytes, exact)
        self.assertEqual(packed.retained_sources, (1,))
        self.assertEqual(packed.omitted_sources, ())
        self.assertEqual(packed.tools, TOOLS)
        self.assertEqual(packed.messages[-1], history[0].result)
        with self.assertRaises(ContextError):
            pack_context(MANDATORY, TOOLS, history, max_bytes=exact - 1)

    def test_newest_complete_pairs_and_deterministic_omissions(self) -> None:
        history = (pair(1), pair(2), pair(3), pair(4))
        cap = measure(history[2:])
        packed = pack_context(MANDATORY, TOOLS, history, max_bytes=cap)
        self.assertEqual(packed.retained_sources, (3, 4))
        self.assertEqual(packed.omitted_sources, (1, 2))
        self.assertEqual(packed.messages[:2], MANDATORY)
        self.assertEqual(
            packed.messages[2:],
            (
                history[2].assistant,
                history[2].result,
                history[3].assistant,
                history[3].result,
            ),
        )
        self.assertEqual(packed.context_bytes, _context_size(list(packed.messages), TOOLS))
        self.assertEqual(packed, pack_context(MANDATORY, TOOLS, history, max_bytes=cap))
        self.assertEqual(len(history), 4)
        InferenceRequest(OperationContext("run", "request", 100), packed.messages, packed.tools)

    def test_unknown_and_error_evidence_remain_mandatory(self) -> None:
        history = (
            pair(1, status=ExecutionStatus.UNKNOWN),
            pair(2),
            pair(3, status=ExecutionStatus.REJECTED),
            pair(4),
        )
        cap = measure((history[0], history[2], history[3]))
        packed = pack_context(MANDATORY, TOOLS, history, max_bytes=cap)
        self.assertEqual(packed.retained_sources, (1, 3, 4))
        self.assertEqual(packed.omitted_sources, (2,))
        with self.assertRaises(ContextError):
            pack_context(MANDATORY, TOOLS, history, max_bytes=cap - 1)

    def test_mandatory_and_schema_overflow(self) -> None:
        cap = measure(())
        packed = pack_context(MANDATORY, TOOLS, (), max_bytes=cap)
        self.assertEqual(packed.context_bytes, cap)
        with self.assertRaises(ContextError):
            pack_context(MANDATORY, TOOLS, (), max_bytes=cap - 1)
        with self.assertRaises(ContextError):
            pack_context(MANDATORY, TOOLS * 2, (), max_bytes=MAX_CONTEXT_BYTES)
        with self.assertRaises(ContextError):
            pack_context(MANDATORY[:1], TOOLS, (), max_bytes=MAX_CONTEXT_BYTES)
        with self.assertRaises(ContextError):
            pack_context((pair(1).result,), TOOLS, (), max_bytes=MAX_CONTEXT_BYTES)

    def test_malformed_pair_and_duplicate_omitted_identity(self) -> None:
        original = pair(1)
        for result in (
            Message(Role.USER, "not a result"),
            Message(Role.TOOL, "other", tool_call_id="different"),
        ):
            with self.subTest(role=result.role), self.assertRaises(ContextError):
                replace(original, result=result)
        with self.assertRaises(ContextError):
            replace(original, assistant=Message(Role.ASSISTANT))
        duplicate = replace(original, source=2)
        with self.assertRaises(ContextError):
            pack_context(MANDATORY, TOOLS, (original, duplicate), max_bytes=measure((original,)))
        with self.assertRaises(ContextError):
            pack_context(MANDATORY, TOOLS, (pair(2), original), max_bytes=MAX_CONTEXT_BYTES)

    def test_source_bounds_even_when_old_history_would_be_omitted(self) -> None:
        history = tuple(pair(i + 1) for i in range(MAX_HISTORY_PAIRS + 1))
        with self.assertRaises(ContextError):
            pack_context(MANDATORY, TOOLS, history, max_bytes=MAX_CONTEXT_BYTES)
        history = (pair(1, text="x" * (MAX_CONTEXT_BYTES + 1)), pair(2))
        with self.assertRaises(ContextError):
            pack_context(MANDATORY, TOOLS, history, max_bytes=measure((history[1],)))
        history = tuple(pair(i + 1, text="x" * MAX_CONTEXT_BYTES) for i in range(5))
        with self.assertRaises(ContextError):
            pack_context(MANDATORY, TOOLS, history, max_bytes=MAX_CONTEXT_BYTES)
        for invalid in (True, 0, MAX_CONTEXT_BYTES + 1):
            with self.subTest(limit=invalid), self.assertRaises(ContextError):
                pack_context(MANDATORY, TOOLS, (), max_bytes=invalid)

    def test_verified_state_projection_only_selected_facts(self) -> None:
        key = ActionKey("prior", "action")
        scope = SecretScope("agent", REF, "destination", "private-field")
        reference = SecretRef("private-reference-canary", scope, 1)
        snapshot = StateSnapshot(
            SCOPE,
            1,
            (RecordedFact(Fact("ready", True), key), RecordedFact(Fact("private-fact", 7), key)),
            (RecordedReference(reference, key),),
        )
        message = project_verified_state(snapshot, SCOPE, ("ready",))
        data = JsonObject(message.text).to_mapping()
        self.assertEqual(
            data,
            {
                "kind": "verified_state",
                "authority": "data_only",
                "version": 1,
                "facts": [
                    {"name": "ready", "value": True, "source": {"run": "prior", "action": "action"}}
                ],
            },
        )
        self.assertEqual(message.role, Role.USER)
        self.assertNotIn("private", message.text)
        with self.assertRaises(ContextError):
            project_verified_state(snapshot, replace(SCOPE, agent_id="other"), ("ready",))
        with self.assertRaises(ContextError):
            project_verified_state(snapshot, SCOPE, ("ready", "ready"))
