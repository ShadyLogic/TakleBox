"""Run-local single-use approval records; trusted operator decisions only."""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from taklebox.core.policy import Decision, EffectiveAction, PolicySnapshot
from taklebox.core.registry import ToolRegistry
from taklebox.core.secret_store import SecretStore

APPROVAL_VERSION = 1
MAX_APPROVAL_TTL = 300
MAX_APPROVAL_RECORDS = 1024


class ApprovalError(ValueError):
    """Sanitized failure to record an operator decision."""


class OperatorDecision(StrEnum):
    APPROVE = "approve"
    DENY = "deny"


class ApprovalCheck(StrEnum):
    APPROVED = "approved"
    NO_RECORD = "no_record"
    ALREADY_USED = "already_used"
    DENIED = "denied"
    MISMATCH = "mismatch"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    POLICY_DENIED = "policy_denied"
    CLOCK_INVALID = "clock_invalid"


@dataclass(frozen=True, slots=True)
class ApprovalRecord:
    """Evidence of a decision, not a bearer token or independently valid grant."""

    version: int
    approver_id: str
    run_id: str
    action_id: str
    call_id: str
    action_digest: str
    decision: OperatorDecision
    issued_at: float
    expires_at: float


def _valid_identity(value: str) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 1024


class ApprovalBook:
    """One trusted serial executor owns this in-memory book for one run."""

    def __init__(
        self,
        run_id: str,
        approver_id: str,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_records: int = MAX_APPROVAL_RECORDS,
    ) -> None:
        if not _valid_identity(run_id) or not _valid_identity(approver_id):
            raise ApprovalError("invalid approval identity")
        if type(max_records) is not int or not 1 <= max_records <= MAX_APPROVAL_RECORDS:
            raise ApprovalError("invalid approval record limit")
        self._run_id = run_id
        self._approver_id = approver_id
        self._clock = clock
        self._max_records = max_records
        self._records: dict[str, ApprovalRecord] = {}
        self._call_ids: set[str] = set()
        self._used: set[str] = set()
        self._last_time: float | None = None
        self._clock_invalid = False

    def _now(self) -> float | None:
        if self._clock_invalid:
            return None
        try:
            raw = self._clock()
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise ValueError("invalid clock")
            now = float(raw)
            if not math.isfinite(now) or (self._last_time is not None and now < self._last_time):
                raise ValueError("invalid clock")
        except Exception:
            self._clock_invalid = True
            return None
        self._last_time = now
        return now

    def record_decision(
        self,
        action: EffectiveAction,
        policy: PolicySnapshot,
        registry: ToolRegistry,
        decision: OperatorDecision,
        *,
        ttl_seconds: float,
        store: SecretStore | None = None,
    ) -> ApprovalRecord:
        """Record only an actual trusted operator decision for the reviewed action."""
        if action.scope.run_id != self._run_id or not isinstance(decision, OperatorDecision):
            raise ApprovalError("invalid approval decision or run")
        if (
            isinstance(ttl_seconds, bool)
            or not isinstance(ttl_seconds, (int, float))
            or not 0 < ttl_seconds <= MAX_APPROVAL_TTL
        ):
            raise ApprovalError("invalid approval lifetime")
        if action.action_id in self._records or action.call_id in self._call_ids:
            raise ApprovalError("duplicate approval action or call")
        if len(self._records) >= self._max_records:
            raise ApprovalError("approval record limit reached")
        if policy.evaluate(action, registry, store=store).decision != Decision.APPROVAL_REQUIRED:
            raise ApprovalError("current policy does not require approval")
        now = self._now()
        if now is None:
            raise ApprovalError("invalid approval clock")
        expires_at = now + ttl_seconds
        if not math.isfinite(expires_at) or expires_at <= now:
            raise ApprovalError("invalid approval expiry")
        record = ApprovalRecord(
            APPROVAL_VERSION,
            self._approver_id,
            self._run_id,
            action.action_id,
            action.call_id,
            action.digest(),
            decision,
            now,
            expires_at,
        )
        self._records[action.action_id] = record
        self._call_ids.add(action.call_id)
        return record

    def consume(
        self,
        action: EffectiveAction,
        policy: PolicySnapshot,
        registry: ToolRegistry,
        *,
        cancelled: bool = False,
        store: SecretStore | None = None,
    ) -> ApprovalCheck:
        """Burn a found decision on first attempt; recheck policy before authorization."""
        record = self._records.get(action.action_id)
        if record is None:
            return ApprovalCheck.NO_RECORD
        if action.action_id in self._used:
            return ApprovalCheck.ALREADY_USED
        self._used.add(action.action_id)
        if cancelled is not False:
            return ApprovalCheck.CANCELLED
        if (
            record.version != APPROVAL_VERSION
            or record.approver_id != self._approver_id
            or record.run_id != self._run_id
            or action.scope.run_id != self._run_id
            or record.call_id != action.call_id
            or record.action_digest != action.digest()
        ):
            return ApprovalCheck.MISMATCH
        if record.decision != OperatorDecision.APPROVE:
            return ApprovalCheck.DENIED
        if policy.evaluate(action, registry, store=store).decision != Decision.APPROVAL_REQUIRED:
            return ApprovalCheck.POLICY_DENIED
        now = self._now()
        if now is None:
            return ApprovalCheck.CLOCK_INVALID
        if now >= record.expires_at:
            return ApprovalCheck.EXPIRED
        return ApprovalCheck.APPROVED
