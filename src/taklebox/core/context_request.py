"""Compose pure packing with trusted accounting before any generation."""

from taklebox.core.context_packer import ContextPair, PackedContext, pack_context
from taklebox.core.contracts import InferenceRequest, Message, OperationContext, ProjectedTool
from taklebox.core.input_accounting import (
    AccountedInput,
    AccountingError,
    AccountingStop,
    account_request,
)
from taklebox.core.ports import InferenceProvider


async def prepare_context(
    provider: InferenceProvider,
    context: OperationContext,
    mandatory: tuple[Message, ...],
    tools: tuple[ProjectedTool, ...],
    history: tuple[ContextPair, ...],
    *,
    max_bytes: int,
    output_tokens: int,
) -> tuple[PackedContext, InferenceRequest, AccountedInput]:
    """On window overflow, remove oldest eligible whole pairs and reaccount.

    Every attempt shares the original absolute deadline. At least one pair
    is removed on each retry, or packing refuses mandatory overflow.
    Only the exact request returned with validated accounting may be sent.
    """
    while True:
        packed = pack_context(mandatory, tools, history, max_bytes=max_bytes)
        request = InferenceRequest(
            context,
            packed.messages,
            packed.tools,
            token_budget=output_tokens,
        )
        try:
            accounted = await account_request(provider, request)
        except AccountingError as error:
            if error.reason != AccountingStop.WINDOW:
                raise
            max_bytes = packed.context_bytes - 1
        else:
            return packed, request, accounted
