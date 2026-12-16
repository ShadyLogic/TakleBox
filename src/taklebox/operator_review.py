"""Bounded terminal approval for the credential-free synthetic fixture only."""

import asyncio
import json
import os
import termios
from collections.abc import Awaitable, Callable

from taklebox.core.approval import OperatorDecision
from taklebox.core.policy import ActionEffect, EffectiveAction

MAX_REVIEW_DISPLAY = 4096
MAX_REPLY_BYTES = 128
REVIEW_SECONDS = 15.0


async def _terminal_exchange(display: bytes) -> bytes:
    """No piped approval, background input thread, or indefinite read."""
    fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    loop = asyncio.get_running_loop()
    response: asyncio.Future[bytes] = loop.create_future()

    def ready() -> None:
        if response.done():
            return
        try:
            reply = os.read(fd, MAX_REPLY_BYTES + 1)
        except BlockingIOError:
            return
        except OSError:
            reply = b""
        response.set_result(reply)

    try:
        if (
            not os.isatty(fd)
            or os.tcgetpgrp(fd) != os.getpgrp()
            or not termios.tcgetattr(fd)[3] & termios.ICANON
        ):
            return b""
        termios.tcflush(fd, termios.TCIFLUSH)
        if os.write(fd, display) != len(display):
            return b""
        loop.add_reader(fd, ready)
        try:
            return await response
        finally:
            loop.remove_reader(fd)
    finally:
        os.close(fd)


async def review_fixture_action(
    action: EffectiveAction,
    *,
    exchange: Callable[[bytes], Awaitable[bytes]] = _terminal_exchange,
) -> OperatorDecision:
    """Review the exact effective action, not model text or a blanket grant."""
    if action.secret_references or action.effect != ActionEffect.READ_ONLY:
        return OperatorDecision.DENY
    try:
        digest = action.digest()
        document = json.dumps(
            {
                "mode": "offline_synthetic_only",
                "agent": action.scope.agent_id,
                "run": action.scope.run_id,
                "action": action.action_id,
                "server": action.ref.server_id,
                "tool": action.ref.name,
                "schema_digest": action.ref.schema_digest,
                "destination": action.destination,
                "effect": action.effect.value,
                "arguments": action.arguments.to_mapping(),
                "action_digest": digest,
                "state_version": action.scope.state_version,
            },
            ensure_ascii=True,
            sort_keys=True,
            indent=2,
        )
        display = (
            "\nSYNTHETIC ACTION REVIEW (no external execution)\n"
            + document
            + "\nType approve followed by the full action digest, or deny.\n> "
        ).encode("ascii")
        if len(display) > MAX_REVIEW_DISPLAY:
            return OperatorDecision.DENY
        loop = asyncio.get_running_loop()
        deadline = loop.time() + REVIEW_SECONDS
        async with asyncio.timeout_at(deadline):
            reply = await exchange(display)
        if (
            loop.time() < deadline
            and type(reply) is bytes
            and reply == f"approve {digest}\n".encode("ascii")
        ):
            return OperatorDecision.APPROVE
    except (OSError, ValueError, RuntimeError, termios.error):
        pass
    return OperatorDecision.DENY
