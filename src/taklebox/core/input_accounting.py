"""Trusted request-specific provider accounting; never generate or dispatch."""

import asyncio
from dataclasses import dataclass
from enum import StrEnum

from taklebox.core.contracts import InferenceRequest, ProviderInputAccounting
from taklebox.core.ports import AccountingProvider, InferenceProvider

MAX_ACCOUNTED_INPUT = 1048576
MAX_OUTPUT_RESERVE = 32768


class AccountingStop(StrEnum):
    UNSUPPORTED = "unsupported"
    INVALID = "invalid"
    WINDOW = "window"
    DEADLINE = "deadline"
    PROVIDER = "provider"


class AccountingError(ValueError):
    """Fixed accounting diagnostic, without provider data or request content."""

    def __init__(self, reason: AccountingStop) -> None:
        self.reason = reason
        super().__init__(reason.value)


@dataclass(frozen=True, slots=True)
class AccountedInput:
    """Validated input upper bound and output reservation for one exact request."""

    input_tokens: int
    output_tokens: int
    context_window: int


def _check_deadline(request: InferenceRequest) -> None:
    task = asyncio.current_task()
    if task is not None and task.cancelling():
        raise asyncio.CancelledError
    if asyncio.get_running_loop().time() >= request.context.deadline:
        raise AccountingError(AccountingStop.DEADLINE)


async def account_request(
    provider: InferenceProvider,
    request: InferenceRequest,
) -> AccountedInput:
    """Require fresh trusted capability and complete-input accounting.

    The adapter must establish an effective window and conservative upper
    bound for this exact immutable request, including templates, options,
    tool schemas and all framing. Neither model output nor byte length is
    a token count. No cached capability, inferred bound, or generation here.
    """
    if not isinstance(request, InferenceRequest):
        raise AccountingError(AccountingStop.INVALID)
    if (
        type(request.token_budget) is not int
        or not 1 <= request.token_budget <= MAX_OUTPUT_RESERVE
    ):
        raise AccountingError(AccountingStop.INVALID)
    _check_deadline(request)
    if not isinstance(provider, AccountingProvider):
        raise AccountingError(AccountingStop.UNSUPPORTED)
    try:
        async with asyncio.timeout_at(request.context.deadline):
            evidence = await provider.account_input(request)
        _check_deadline(request)
    except TimeoutError:
        raise AccountingError(AccountingStop.DEADLINE) from None
    except AccountingError:
        raise
    except Exception:
        raise AccountingError(AccountingStop.PROVIDER) from None
    if evidence is None:
        raise AccountingError(AccountingStop.UNSUPPORTED)
    if not isinstance(evidence, ProviderInputAccounting):
        raise AccountingError(AccountingStop.INVALID)
    if type(evidence.tool_calling) is not bool:
        raise AccountingError(AccountingStop.INVALID)
    if not evidence.tool_calling:
        raise AccountingError(AccountingStop.UNSUPPORTED)
    if evidence.context_window is None or evidence.input_tokens is None:
        raise AccountingError(AccountingStop.UNSUPPORTED)
    if (
        type(evidence.context_window) is not int
        or evidence.context_window <= 0
        or type(evidence.input_tokens) is not int
        or not 1 <= evidence.input_tokens <= MAX_ACCOUNTED_INPUT
    ):
        raise AccountingError(AccountingStop.INVALID)
    if evidence.input_tokens + request.token_budget > evidence.context_window:
        raise AccountingError(AccountingStop.WINDOW)
    return AccountedInput(evidence.input_tokens, request.token_budget, evidence.context_window)
