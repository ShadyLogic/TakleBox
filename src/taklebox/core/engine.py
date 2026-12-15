"""Single bounded synthetic execution path with optional state and scoped credentials."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum

from taklebox.core.application import ApplicationContract
from taklebox.core.approval import ApprovalBook, ApprovalCheck, ApprovalRecord, OperatorDecision
from taklebox.core.budget import BudgetError, BudgetLimits, BudgetStop, BudgetUsage, RunBudget
from taklebox.core.context_packer import ContextError, ContextPair, project_verified_state
from taklebox.core.context_request import prepare_context
from taklebox.core.contracts import (
    Effect,
    EvidenceLevel,
    ExecutionOutcome,
    ExecutionStatus,
    FailureKind,
    FinishReason,
    InferenceRequest,
    JsonObject,
    JsonValue,
    Message,
    OperationContext,
    ProjectedTool,
    RawToolResult,
    Role,
    ToolRef,
)
from taklebox.core.credentials import CredentialError, ManagedProjection, SecretRef, SecretScope
from taklebox.core.input_accounting import AccountingError, AccountingStop
from taklebox.core.ledger import EventKind, EventReason
from taklebox.core.ledger_run import LedgerCoverage, LedgerRun, LedgerStateStore
from taklebox.core.policy import (
    ActionEffect,
    ActionScope,
    Decision,
    EffectiveAction,
    PolicyError,
    PolicyGrant,
    PolicySnapshot,
    registry_digest,
)
from taklebox.core.ports import InferenceProvider, ToolTransport
from taklebox.core.registry import RegistryError, ToolRegistry
from taklebox.core.secret_store import SecretStore, SecretValue
from taklebox.core.state import (
    DispatchIntent,
    StateDelta,
    StateError,
    StateScope,
    StateSnapshot,
    StateStore,
    TerminalRecord,
)
from taklebox.core.validation import validate_arguments


class StopReason(StrEnum):
    COMPLETE = "complete"
    LIMIT = "limit"
    DENIED = "denied"
    REJECTED = "rejected"
    INVALID = "invalid"
    PROVIDER = "provider"
    TIMEOUT = "timeout"
    UNCERTAIN = "uncertain"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class FixtureGrant:
    """Trusted fixture-only read classification, not a remote annotation or YAML grant."""

    ref: ToolRef
    result_fields: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RunLimits:
    """Compatibility limits for the M1 fixture API."""

    max_calls: int = 8
    max_tokens: int = 1024
    request_timeout: float = 15
    max_result_bytes: int = 65536
    max_context_bytes: int = 65536

    def __post_init__(self) -> None:
        if (
            not 0 <= self.max_calls <= 100
            or not 1 <= self.max_tokens <= 32768
            or not 0 < self.request_timeout <= 300
            or not 1 <= self.max_result_bytes <= 1048576
            or not 1 <= self.max_context_bytes <= 1048576
        ):
            raise ValueError("invalid fixture run limits")


_DEFAULT_LIMITS = RunLimits()
_CONTROLLED_LIMITS = BudgetLimits()


@dataclass(frozen=True, slots=True)
class RunReport:
    stop: StopReason
    outcomes: tuple[ExecutionOutcome, ...]
    dispatched: int
    final_text: str = field(default="", repr=False)
    budget: BudgetUsage | None = None
    ledger_coverage: LedgerCoverage = LedgerCoverage.NON_LEDGER
    omitted_context_sources: tuple[int, ...] = ()


class RunCancelled(asyncio.CancelledError):
    """Cancellation still propagates, with only in-memory synthetic evidence."""

    def __init__(self, report: RunReport) -> None:
        self.report = report
        super().__init__("synthetic run cancelled")


@dataclass(frozen=True, slots=True)
class FixtureTarget:
    """One operator-bound synthetic transport; not a network authorization token."""

    server_id: str
    destination: str = field(repr=False)
    transport: ToolTransport = field(repr=False)
    result_fields: tuple[FixtureGrant, ...] = ()

    def __post_init__(self) -> None:
        if not self.server_id.strip() or not self.destination.strip():
            raise ValueError("invalid fixture target")
        refs = {entry.ref for entry in self.result_fields}
        if len(refs) != len(self.result_fields) or any(
            ref.server_id != self.server_id for ref in refs
        ):
            raise ValueError("invalid fixture result selection")


type CurrentPolicy = Callable[[], tuple[PolicySnapshot, ToolRegistry]]
type Approver = Callable[[EffectiveAction], Awaitable[OperatorDecision]]
type PrepareArguments = Callable[[EffectiveAction], JsonObject]
type InputBound = Callable[[int], int | None]


def _size(value: str) -> int:
    return len(value.encode("utf-8"))


def _context_size(messages: list[Message], tools: tuple[ProjectedTool, ...]) -> int:
    # Canonical synthetic context representation, not a real provider tokenizer.
    history: list[JsonValue] = [
        {
            "role": message.role.value,
            "text": message.text,
            "tool_call_id": message.tool_call_id,
            "proposals": [
                {
                    "id": item.call_id,
                    "alias": item.alias,
                    "arguments": item.arguments.to_mapping(),
                }
                for item in message.proposals
            ],
        }
        for message in messages
    ]
    schemas: list[JsonValue] = [
        {"alias": tool.alias, "schema": tool.schema.to_mapping(), "description": tool.description}
        for tool in tools
    ]
    return len(JsonObject.from_mapping({"messages": history, "tools": schemas}).text)


def fixture_input_bound(context_bytes: int) -> int:
    """Conservative synthetic accounting only; not validated for a real model."""
    return context_bytes + 256


def _render(raw: RawToolResult, fields: tuple[str, ...]) -> str:
    selected: dict[str, JsonValue] = {}
    if raw.structured is not None:
        data = raw.structured.to_mapping()
        for key in fields:
            value = data.get(key)
            if key in data and not isinstance(value, (dict, list)):
                selected[key] = value
    return JsonObject.from_mapping(
        {"status": "SUCCESS", "evidence": "PROTOCOL", "state_changed": None, "data": selected}
    ).text


def _project_controlled(
    policy: PolicySnapshot,
    registry: ToolRegistry,
    target: FixtureTarget,
    snapshot: StateSnapshot | None,
    store: SecretStore | None,
) -> tuple[tuple[ProjectedTool, ...], dict[str, tuple[SecretRef, ...]]]:
    grants = {
        grant.ref: grant
        for grant in policy.grants
        if grant.ref.server_id == target.server_id
        and grant.destination == target.destination
        and grant.effect != ActionEffect.DESTRUCTIVE
        and (not grant.managed_fields or (snapshot is not None and store is not None))
    }
    tools: list[ProjectedTool] = []
    bindings: dict[str, tuple[SecretRef, ...]] = {}
    for tool in registry.project(tuple(grants)):
        grant = grants[tool.ref]
        if not grant.managed_fields:
            tools.append(tool)
            continue
        if snapshot is None or store is None:
            continue
        try:
            scopes = tuple(
                SecretScope(policy.scope.agent_id, tool.ref, target.destination, name)
                for name in grant.managed_fields
            )
            references = tuple(store.current(scope) for scope in scopes)
            if not snapshot.contains_references(references):
                continue
            plan = ManagedProjection(
                policy.scope.agent_id,
                tool.ref,
                target.destination,
                registry.resolve(tool.alias).effective_schema,
                grant.managed_fields,
                references,
            )
            tools.append(plan.project(registry))
            bindings[tool.alias] = references
        except Exception:
            # Unavailable or malformed bindings are never exposed.
            continue
    return tuple(tools), bindings


def _resolve_arguments(
    action: EffectiveAction, schema: JsonObject, store: SecretStore | None
) -> JsonObject:
    if not action.secret_references:
        return action.arguments
    if store is None:
        raise CredentialError("credential store required")
    data = action.arguments.to_mapping()
    for reference in action.secret_references:
        scope = reference.scope
        if scope.field_name in data or store.current(scope) != reference:
            raise CredentialError("invalid managed argument binding")
        value = store.resolve(scope, reference)
        if not isinstance(value, SecretValue):
            raise CredentialError("invalid resolved value")
        data[scope.field_name] = value.value
    arguments = JsonObject.from_mapping(data)
    if not validate_arguments(arguments, schema):
        raise CredentialError("invalid resolved arguments")
    return arguments


def _check_cancellation() -> None:
    task = asyncio.current_task()
    if task is not None and task.cancelling():
        raise asyncio.CancelledError


def _budget_stop(error: BudgetError) -> StopReason:
    if error.reason == BudgetStop.DEADLINE:
        return StopReason.TIMEOUT
    if error.reason == BudgetStop.CANCELLED:
        return StopReason.CANCELLED
    return StopReason.LIMIT


async def run_controlled(
    provider: InferenceProvider,
    target: FixtureTarget,
    current: CurrentPolicy,
    objective: str,
    context: OperationContext,
    limits: BudgetLimits = _CONTROLLED_LIMITS,
    *,
    input_bound: InputBound,
    approver_id: str = "fixture-operator",
    approve: Approver | None = None,
    prepare_arguments: PrepareArguments | None = None,
    approval_ttl: float = 30,
    state_store: StateStore | None = None,
    ledger_store: LedgerStateStore | None = None,
    secret_store: SecretStore | None = None,
    application_contracts: tuple[ApplicationContract, ...] = (),
    context_facts: tuple[str, ...] = (),
) -> RunReport:
    """Compose the same controlled path, with explicit opt-in durable ledger evidence."""
    coverage = LedgerCoverage.NON_LEDGER
    if ledger_store is not None:
        coverage = LedgerCoverage.NOT_STARTED
        if state_store is not None or not isinstance(ledger_store, LedgerStateStore):
            return RunReport(StopReason.DENIED, (), 0, ledger_coverage=coverage)
        state_store = ledger_store
    if (secret_store is not None or application_contracts) and state_store is None:
        return RunReport(StopReason.DENIED, (), 0, ledger_coverage=coverage)
    if (
        not isinstance(application_contracts, tuple)
        or any(not isinstance(item, ApplicationContract) for item in application_contracts)
        or len({item.ref for item in application_contracts}) != len(application_contracts)
    ):
        return RunReport(StopReason.DENIED, (), 0, ledger_coverage=coverage)
    contracts = {item.ref: item for item in application_contracts}
    loop = asyncio.get_running_loop()
    try:
        budget = RunBudget(context.deadline, limits, clock=loop.time)
    except BudgetError as error:
        return RunReport(_budget_stop(error), (), 0, ledger_coverage=coverage)
    book = ApprovalBook(context.run_id, approver_id, clock=loop.time)
    outcomes: list[ExecutionOutcome] = []
    dispatched = 0
    run_scope: StateScope | None = None
    ledger_run: LedgerRun | None = None
    invoked_at: datetime | None = None
    messages = [Message(Role.USER, objective)]
    history: list[ContextPair] = []
    omitted_sources: set[int] = set()
    seen: set[str] = set()
    selections = {entry.ref: entry.result_fields for entry in target.result_fields}

    def report(
        stop: StopReason,
        text: str = "",
        *,
        reason: EventReason | None = None,
    ) -> RunReport:
        usage = budget.usage()
        durable = coverage
        if ledger_run is not None:
            if reason is None:
                reason = {
                    StopReason.COMPLETE: EventReason.COMPLETE,
                    StopReason.LIMIT: EventReason.LIMIT,
                    StopReason.DENIED: EventReason.POLICY,
                    StopReason.REJECTED: EventReason.REJECTED,
                    StopReason.INVALID: EventReason.INVALID,
                    StopReason.PROVIDER: EventReason.PROVIDER,
                    StopReason.TIMEOUT: EventReason.TIMEOUT,
                    StopReason.UNCERTAIN: EventReason.UNCERTAIN,
                    StopReason.CANCELLED: EventReason.CANCELLED,
                }[stop]
            durable = ledger_run.finish(reason)
            if durable != LedgerCoverage.STOPPED:
                if stop not in (StopReason.UNCERTAIN, StopReason.CANCELLED):
                    stop = StopReason.DENIED
                text = ""
        return RunReport(
            stop,
            tuple(outcomes),
            dispatched,
            text,
            usage,
            durable,
            tuple(sorted(omitted_sources)),
        )

    def refusal(
        operation: OperationContext,
        status: ExecutionStatus,
        *,
        reason: EventReason | None = None,
    ) -> RunReport:
        outcomes.append(ExecutionOutcome(operation, status, EvidenceLevel.NONE, False))
        try:
            budget.record_error()
        except BudgetError:
            pass
        stop = StopReason.INVALID if status == ExecutionStatus.INVALID else StopReason.DENIED
        return report(stop, reason=reason)

    def charge_error() -> None:
        try:
            budget.record_error()
        except BudgetError:
            pass

    def operation(label: str, deadline: float) -> OperationContext:
        return OperationContext(context.run_id, f"{context.correlation_id}:{label}", deadline)

    def checked_state(scope: StateScope, version: str) -> StateSnapshot:
        if state_store is None:
            raise StateError("state store required")
        snapshot = state_store.load(scope)
        if (
            snapshot.scope != scope
            or str(snapshot.version) != version
            or state_store.unresolved(scope)
        ):
            raise StateError("stale or unresolved state")
        return snapshot

    def persist(
        intent: DispatchIntent | None,
        outcome: ExecutionOutcome,
        delta: StateDelta | None = None,
    ) -> bool:
        if delta is None:
            delta = StateDelta()
        if intent is None:
            return delta.empty
        if state_store is None:
            return False
        try:
            terminal = TerminalRecord(intent.key, outcome, datetime.now(UTC))
            if ledger_run is not None:
                ledger_run.commit(intent, terminal, delta, invoked_at)
            else:
                state_store.commit(intent, terminal, delta)
            return True
        except Exception:
            # No retry: a failed commit may leave pending or already committed evidence.
            return False

    try:
        while True:
            _check_cancellation()
            budget.check()
            try:
                policy, registry = current()
                if (
                    policy.scope.run_id != context.run_id
                    or policy.scope.snapshot_digest != registry_digest(registry)
                ):
                    return report(StopReason.DENIED)
                snapshot: StateSnapshot | None = None
                if state_store is not None:
                    scope = StateScope(policy.scope.agent_id, target.server_id, target.destination)
                    if run_scope is not None and run_scope != scope:
                        return report(StopReason.DENIED)
                    if run_scope is None:
                        # Only at new-run entry, never during an active dispatch.
                        observed = datetime.now(UTC)
                        blocked = (
                            ledger_store.recover_ledger(scope, observed)
                            if ledger_store is not None
                            else state_store.recover(scope, observed)
                        )
                        if blocked:
                            return report(StopReason.DENIED)
                    run_scope = scope
                    snapshot = checked_state(scope, policy.scope.state_version)
                    if any(item.scope != scope for item in application_contracts):
                        return report(StopReason.DENIED)
                    if ledger_store is not None and ledger_run is None:
                        ledger_run = LedgerRun(ledger_store, scope, context.run_id)
                        ledger_run.start(snapshot)
                projected, bindings = _project_controlled(
                    policy, registry, target, snapshot, secret_store
                )
            except (PolicyError, RegistryError, StateError):
                return report(StopReason.DENIED)
            exposed = {tool.alias: tool for tool in projected}
            mandatory = tuple(messages)
            turn = budget.usage().turns + 1
            if ledger_run is not None:
                if snapshot is None:
                    return report(StopReason.DENIED)
                deadline = min(budget.deadline, budget.check() + limits.request_timeout)
                inference = operation(f"inference:{turn}", deadline)
                try:
                    mandatory += (project_verified_state(snapshot, snapshot.scope, context_facts),)
                    packed, request, accounted = await prepare_context(
                        provider,
                        inference,
                        mandatory,
                        projected,
                        tuple(history),
                        max_bytes=limits.max_context_bytes,
                        output_tokens=limits.max_output_tokens,
                    )
                except ContextError:
                    return report(StopReason.LIMIT)
                except AccountingError as error:
                    stop = (
                        StopReason.TIMEOUT
                        if error.reason == AccountingStop.DEADLINE
                        else StopReason.PROVIDER
                    )
                    reason = (
                        EventReason.TIMEOUT if stop == StopReason.TIMEOUT else EventReason.PROVIDER
                    )
                    ledger_run.run_event(EventKind.PROVIDER_FAILED, reason)
                    return report(stop)
                # Accounting is an await; no stale projection may cross generation.
                _check_cancellation()
                fresh_policy, fresh_registry = current()
                if (
                    fresh_policy != policy
                    or fresh_registry != registry
                    or checked_state(snapshot.scope, policy.scope.state_version) != snapshot
                ):
                    return report(StopReason.DENIED, reason=EventReason.STALE)
                fresh_projection = _project_controlled(
                    fresh_policy, fresh_registry, target, snapshot, secret_store
                )
                if fresh_projection != (projected, bindings):
                    return report(StopReason.DENIED, reason=EventReason.STALE)
                if loop.time() >= deadline:
                    return report(StopReason.TIMEOUT)
                budget.reserve_inference(
                    context_bytes=packed.context_bytes,
                    input_token_bound=accounted.input_tokens,
                    output_tokens=accounted.output_tokens,
                )
                retained = set(packed.retained_sources)
                history = [pair for pair in history if pair.source in retained]
                omitted_sources.update(packed.omitted_sources)
            else:
                size = _context_size(messages, projected)
                budget.check_context(size)
                deadline = budget.reserve_inference(
                    context_bytes=size,
                    input_token_bound=input_bound(size),
                    output_tokens=limits.max_output_tokens,
                )
                inference = operation(f"inference:{turn}", deadline)
                try:
                    request = InferenceRequest(
                        inference,
                        tuple(messages),
                        projected,
                        token_budget=limits.max_output_tokens,
                    )
                except Exception:
                    charge_error()
                    return report(StopReason.PROVIDER)
            try:
                _check_cancellation()
                if loop.time() >= deadline:
                    raise TimeoutError
                async with asyncio.timeout_at(deadline):
                    result = await provider.generate(request)
                if loop.time() >= deadline:
                    raise TimeoutError
            except TimeoutError:
                charge_error()
                if ledger_run is not None:
                    ledger_run.run_event(EventKind.PROVIDER_FAILED, EventReason.TIMEOUT)
                return report(StopReason.TIMEOUT)
            except Exception:
                charge_error()
                if ledger_run is not None:
                    ledger_run.run_event(EventKind.PROVIDER_FAILED, EventReason.PROVIDER)
                return report(StopReason.PROVIDER)
            _check_cancellation()
            try:
                budget.finish_inference(result.usage)
            except BudgetError:
                if ledger_run is not None:
                    ledger_run.run_event(EventKind.PROVIDER_FAILED, EventReason.INVALID)
                raise
            if result.context != inference:
                charge_error()
                if ledger_run is not None:
                    ledger_run.run_event(EventKind.PROVIDER_FAILED, EventReason.MALFORMED)
                return report(StopReason.PROVIDER)
            if result.finish == FinishReason.STOP:
                budget.check_context(_size(result.text))
                return report(StopReason.COMPLETE, result.text)
            if result.finish != FinishReason.TOOL_CALLS:
                charge_error()
                if ledger_run is not None:
                    ledger_run.run_event(EventKind.PROVIDER_FAILED, EventReason.PROVIDER)
                return report(StopReason.PROVIDER)
            count = len(result.proposals)
            if ledger_run is not None:
                if count == 1:
                    ledger_run.proposed(f"call:{turn}")
                elif count > 1:
                    ledger_run.batch_refused(count)
                else:
                    ledger_run.run_event(EventKind.PROVIDER_FAILED, EventReason.MALFORMED)
            budget.record_proposals(count)
            if count != 1:
                charge_error()
                return report(StopReason.LIMIT)
            proposal = result.proposals[0]
            pending = operation(f"call:{turn}", budget.deadline)
            tool = exposed.get(proposal.alias)
            if tool is None:
                return refusal(pending, ExecutionStatus.DENIED, reason=EventReason.UNKNOWN_TOOL)
            if ledger_run is not None:
                # Bound retained duplicate-detection metadata independently of packed history.
                if len(proposal.call_id) > 1024 or _size(proposal.call_id) > 1024:
                    return refusal(pending, ExecutionStatus.INVALID)
            if proposal.call_id in seen:
                return refusal(pending, ExecutionStatus.INVALID, reason=EventReason.DUPLICATE)
            if not validate_arguments(proposal.arguments, tool.schema):
                return refusal(pending, ExecutionStatus.INVALID)
            seen.add(proposal.call_id)
            descriptor = registry.resolve(tool.alias)
            expected_references = bindings.get(tool.alias, ())
            application = contracts.get(tool.ref)
            if not expected_references:
                if not validate_arguments(proposal.arguments, descriptor.effective_schema):
                    return refusal(pending, ExecutionStatus.INVALID)
            try:
                # Retain provider IDs only in the in-memory conversation and duplicate check.
                # Ledger-mode durable identity is owned by the runtime, not model output.
                prepared = (
                    replace(proposal, call_id=f"call:{turn}")
                    if ledger_run is not None
                    else proposal
                )
                action = policy.prepare(
                    registry,
                    prepared,
                    target.destination,
                    f"action:{turn}",
                    store=secret_store,
                )
                if set(action.secret_references) != set(expected_references):
                    return refusal(pending, ExecutionStatus.DENIED)
                if action.secret_references:
                    if snapshot is None:
                        return refusal(pending, ExecutionStatus.DENIED)
                    if not snapshot.contains_references(action.secret_references):
                        return refusal(pending, ExecutionStatus.DENIED)
                if prepare_arguments is not None:
                    arguments = prepare_arguments(action)
                    if not isinstance(arguments, JsonObject):
                        return refusal(pending, ExecutionStatus.INVALID)
                    action = replace(action, arguments=arguments)
                schema = tool.schema if expected_references else descriptor.effective_schema
                if not validate_arguments(action.arguments, schema):
                    return refusal(pending, ExecutionStatus.INVALID)
                if ledger_run is not None:
                    ledger_run.validated(action)
                verdict = policy.evaluate(action, registry, store=secret_store)
                if application is not None:
                    application.check_capture(policy, registry, secret_store)
            except ValueError:
                return refusal(pending, ExecutionStatus.DENIED)
            if verdict.decision == Decision.DENY:
                if ledger_run is not None:
                    ledger_run.action_event(EventKind.POLICY_DENIED, reason=EventReason.POLICY)
                return refusal(pending, ExecutionStatus.DENIED)
            if ledger_run is not None:
                kind = (
                    EventKind.APPROVAL_REQUIRED
                    if verdict.decision == Decision.APPROVAL_REQUIRED
                    else EventKind.POLICY_ALLOWED
                )
                ledger_run.action_event(kind)
            if ledger_run is not None and len(result.text) > limits.max_context_bytes:
                return report(StopReason.LIMIT)
            assistant = Message(Role.ASSISTANT, result.text, (proposal,))
            # A new pair must fit mandatory material; older optional pairs may be evicted.
            budget.check_context(_context_size([*mandatory, assistant], projected))
            budget.check_dispatch()
            _check_cancellation()
            approval_record: ApprovalRecord | None = None
            if verdict.decision == Decision.APPROVAL_REQUIRED:
                if approve is None:
                    return refusal(pending, ExecutionStatus.DENIED, reason=EventReason.APPROVAL)
                review_deadline = min(budget.deadline, loop.time() + limits.request_timeout)
                try:
                    async with asyncio.timeout_at(review_deadline):
                        decision = await approve(action)
                    _check_cancellation()
                    if loop.time() >= review_deadline:
                        charge_error()
                        return report(StopReason.TIMEOUT)
                    approval_record = book.record_decision(
                        action,
                        policy,
                        registry,
                        decision,
                        ttl_seconds=approval_ttl,
                        store=secret_store,
                    )
                except TimeoutError:
                    charge_error()
                    return report(StopReason.TIMEOUT)
                except Exception:
                    return refusal(pending, ExecutionStatus.DENIED, reason=EventReason.APPROVAL)
                if ledger_run is not None:
                    if approval_record.decision == OperatorDecision.DENY:
                        ledger_run.action_event(
                            EventKind.APPROVAL_DENIED,
                            reason=EventReason.APPROVAL,
                            reviewer_id=approval_record.approver_id,
                        )
                        return refusal(pending, ExecutionStatus.DENIED)
                    ledger_run.action_event(
                        EventKind.APPROVAL_GRANTED,
                        reviewer_id=approval_record.approver_id,
                    )

            # The trusted caller provides the current policy again after any await.
            # No await between freshness/approval checks and the transport invocation.
            fresh_policy, fresh_registry = current()
            if fresh_policy.evaluate(action, fresh_registry, store=secret_store) != verdict:
                return refusal(pending, ExecutionStatus.DENIED)
            if action.ref.server_id != target.server_id or action.destination != target.destination:
                return refusal(pending, ExecutionStatus.DENIED)
            if state_store is not None:
                if snapshot is None:
                    return refusal(pending, ExecutionStatus.DENIED)
                if checked_state(snapshot.scope, action.scope.state_version) != snapshot:
                    return refusal(pending, ExecutionStatus.DENIED)
            budget.check_dispatch()
            _check_cancellation()
            if verdict.decision == Decision.APPROVAL_REQUIRED:
                approval = book.consume(action, fresh_policy, fresh_registry, store=secret_store)
                if approval != ApprovalCheck.APPROVED:
                    return refusal(pending, ExecutionStatus.DENIED, reason=EventReason.APPROVAL)
                if ledger_run is not None:
                    if approval_record is None:
                        return refusal(pending, ExecutionStatus.DENIED)
                    ledger_run.action_event(
                        EventKind.APPROVAL_CONSUMED,
                        reviewer_id=approval_record.approver_id,
                    )
            deadline = budget.reserve_dispatch()
            call_context = operation(f"call:{turn}", deadline)
            intent: DispatchIntent | None = None
            if state_store is not None:
                if snapshot is None:
                    return refusal(call_context, ExecutionStatus.DENIED)
                try:
                    intent = DispatchIntent.from_action(
                        action, snapshot, call_context, datetime.now(UTC), approval=approval_record
                    )
                    if ledger_run is not None:
                        ledger_run.begin(intent, action)
                    else:
                        state_store.begin(intent)
                except Exception:
                    # No transport invocation, even if persistence had an ambiguous result.
                    return refusal(call_context, ExecutionStatus.DENIED)
            evidence = EvidenceLevel.NONE
            sent = False
            invoked_at = None
            delta = StateDelta()
            known_values: tuple[SecretValue, ...] = ()
            try:
                async with asyncio.timeout_at(deadline):
                    if state_store is not None:
                        if intent is None or snapshot is None:
                            raise StateError("dispatch intent required")
                        if state_store.load(intent.scope) != snapshot:
                            raise StateError("state changed after intent")
                        if state_store.unresolved(intent.scope) != (intent,):
                            raise StateError("dispatch intent no longer current")
                        latest_policy, latest_registry = current()
                        latest_verdict = latest_policy.evaluate(
                            action, latest_registry, store=secret_store
                        )
                        if latest_verdict != verdict:
                            raise StateError("policy changed after intent")
                        if approval_record is not None:
                            if loop.time() >= approval_record.expires_at:
                                raise StateError("approval expired after intent")
                        budget.check()
                    wire_arguments = _resolve_arguments(
                        action, descriptor.effective_schema, secret_store
                    )
                    try:
                        if application is not None and application.capture is not None:
                            resolved = wire_arguments.to_mapping()
                            known_values = tuple(
                                SecretValue(str(resolved[reference.scope.field_name]))
                                for reference in action.secret_references
                            )
                            del resolved
                        if action.secret_references:
                            if state_store is None or intent is None or snapshot is None:
                                raise StateError("managed dispatch intent required")
                            if state_store.load(intent.scope) != snapshot:
                                raise StateError("state changed during resolution")
                            if state_store.unresolved(intent.scope) != (intent,):
                                raise StateError("intent changed during resolution")
                            final_policy, final_registry = current()
                            final_verdict = final_policy.evaluate(
                                action, final_registry, store=secret_store
                            )
                            if final_verdict != verdict or approval_record is None:
                                raise CredentialError("managed authorization changed")
                            if loop.time() >= approval_record.expires_at:
                                raise CredentialError("managed approval expired")
                            budget.check()
                        _check_cancellation()
                        if ledger_run is not None:
                            invoked_at = datetime.now(UTC)
                        sent = True
                        dispatched += 1
                        raw = await target.transport.call(action.ref, wire_arguments, call_context)
                    finally:
                        del wire_arguments
                _check_cancellation()
                if raw.context != call_context:
                    raise ValueError("invalid tool correlation")
                evidence = EvidenceLevel.PROTOCOL
                if application is not None:
                    if snapshot is None or intent is None:
                        raise StateError("application intent required")
                    outcome, delta, selected = application.observe(
                        action, call_context, raw, snapshot, secret_store, known_values=known_values
                    )
                    evidence = outcome.evidence
                    rendered = JsonObject.from_mapping(
                        {
                            "status": outcome.status.value,
                            "evidence": outcome.evidence.value,
                            "state_changed": outcome.state_changed,
                            "data": selected.to_mapping(),
                        }
                    ).text
                else:
                    if raw.is_error:
                        raise ValueError("unverified tool effect")
                    outcome = ExecutionOutcome(
                        call_context, ExecutionStatus.SUCCESS, EvidenceLevel.PROTOCOL, None
                    )
                    if secret_store is None:
                        rendered = _render(raw, selections.get(action.ref, ()))
                    else:
                        rendered = JsonObject.from_mapping(
                            {
                                "status": "SUCCESS",
                                "evidence": "PROTOCOL",
                                "state_changed": None,
                                "data": {},
                            }
                        ).text
                del raw
                known_values = ()
                _check_cancellation()
                budget.finish_dispatch(_size(rendered))
            except asyncio.CancelledError:
                outcome = ExecutionOutcome(
                    call_context,
                    ExecutionStatus.UNKNOWN if sent else ExecutionStatus.DENIED,
                    evidence,
                    None if sent else False,
                    FailureKind.CANCELLED,
                )
                persist(intent, outcome)
                outcomes.append(outcome)
                raise
            except Exception as error:
                charge_error()
                timed_out = isinstance(error, TimeoutError)
                if isinstance(error, BudgetError) and error.reason == BudgetStop.DEADLINE:
                    timed_out = True
                cause = FailureKind.TIMEOUT if timed_out else None
                status = ExecutionStatus.UNKNOWN if sent else ExecutionStatus.DENIED
                if not sent and timed_out:
                    status = ExecutionStatus.TIMEOUT
                outcome = ExecutionOutcome(
                    call_context, status, evidence, None if sent else False, cause
                )
                committed = persist(intent, outcome)
                outcomes.append(outcome)
                if sent or not committed:
                    return report(StopReason.UNCERTAIN)
                return report(StopReason.TIMEOUT if timed_out else StopReason.DENIED)
            if not persist(intent, outcome, delta):
                charge_error()
                outcomes.append(
                    ExecutionOutcome(call_context, ExecutionStatus.UNKNOWN, evidence, None)
                )
                return report(StopReason.UNCERTAIN)
            outcomes.append(outcome)
            _check_cancellation()
            if outcome.status == ExecutionStatus.REJECTED:
                charge_error()
                return report(StopReason.REJECTED)
            budget.record_success()
            result_message = Message(Role.TOOL, rendered, tool_call_id=proposal.call_id)
            if ledger_run is not None:
                history.append(ContextPair(turn, assistant, result_message, outcome.status))
            else:
                messages.extend((assistant, result_message))
    except BudgetError as error:
        return report(_budget_stop(error))
    except asyncio.CancelledError:
        budget.cancel()
        raise RunCancelled(report(StopReason.CANCELLED)) from None
    except Exception:
        # Trusted hook/context failure never grants fallback dispatch.
        charge_error()
        return report(StopReason.DENIED)


async def run_fixture(
    provider: InferenceProvider,
    transport: ToolTransport,
    registry: ToolRegistry,
    grants: tuple[FixtureGrant, ...],
    objective: str,
    context: OperationContext,
    limits: RunLimits = _DEFAULT_LIMITS,
) -> RunReport:
    """M1 compatibility entry point; delegates to the single controlled fixture path."""
    approved = {grant.ref: grant for grant in grants}
    servers = {ref.server_id for ref in approved}
    if len(approved) != len(grants) or len(servers) > 1:
        raise ValueError("duplicate or cross-server fixture grant")
    for projected in registry.project(tuple(approved)):
        if registry.resolve(projected.alias).effect in (Effect.MUTATION, Effect.DESTRUCTIVE):
            raise ValueError("non-read-only fixture grant")
    server = next(iter(servers), "fixture")
    target = FixtureTarget(server, "synthetic-fixture", transport, grants)
    scope = ActionScope(
        "fixture-operator",
        "fixture-agent",
        context.run_id,
        registry_digest(registry),
        "fixture-config-v1",
        "fixture-policy-v1",
        "fixture-integration-v1",
        "fixture-state-v1",
    )
    policy = PolicySnapshot(
        scope,
        tuple(
            PolicyGrant(ref, target.destination, ActionEffect.READ_ONLY, True) for ref in approved
        ),
    )
    controlled_limits = BudgetLimits(
        max_turns=limits.max_calls + 1,
        max_proposals=limits.max_calls,
        max_dispatches=limits.max_calls,
        max_total_tokens=1048576,
        max_output_tokens=limits.max_tokens,
        max_context_bytes=limits.max_context_bytes,
        max_result_bytes=limits.max_result_bytes,
        request_timeout=max(0.001, limits.request_timeout),
        min_dispatch_interval=0.001,
    )
    return await run_controlled(
        provider,
        target,
        lambda: (policy, registry),
        objective,
        context,
        controlled_limits,
        input_bound=fixture_input_bound,
    )
