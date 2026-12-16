"""Private socketpair exchange; no listening socket, process launch or registration."""

from __future__ import annotations

import asyncio
import math
import socket

from taklebox.core.contracts import JsonMapping
from taklebox.providers.worker_wire import FrameError, decode_frame, encode_frame, frame_body_size


class PrivateChannel:
    """Own a single socketpair endpoint; one outstanding exchange, no retries.

    The peer is transferred to a trusted owner. This class does not attest
    peer process identity, descriptor inheritance, or clock-domain parity.
    """

    def __init__(self, endpoint: socket.socket) -> None:
        if endpoint.family != socket.AF_UNIX or endpoint.type != socket.SOCK_STREAM:
            raise FrameError()
        endpoint.setblocking(False)
        self._socket = endpoint
        self._closed = False
        self._busy = False
        self._active: asyncio.Task[object] | None = None

    @classmethod
    def pair(cls) -> tuple[PrivateChannel, socket.socket]:
        parent, peer = socket.socketpair()
        try:
            channel = cls(parent)
            peer.setblocking(False)
            return channel, peer
        except BaseException:
            parent.close()
            peer.close()
            raise

    def close(self) -> None:
        """Close on the owning event loop and cancel any other active exchange."""
        if not self._closed:
            self._closed = True
            if self._active is not None and self._active is not asyncio.current_task():
                self._active.cancel()
            try:
                self._socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self._socket.close()

    async def _read_exact(self, count: int) -> bytes:
        loop = asyncio.get_running_loop()
        result = bytearray()
        while len(result) < count:
            chunk = await loop.sock_recv(self._socket, count - len(result))
            if not chunk:
                raise FrameError()
            result.extend(chunk)
        return bytes(result)

    async def exchange(self, message: JsonMapping, deadline: float) -> JsonMapping:
        """One bounded write/read under the same absolute event-loop deadline."""
        loop = asyncio.get_running_loop()
        if self._closed or self._busy or not math.isfinite(deadline) or loop.time() >= deadline:
            self.close()
            raise FrameError()
        self._busy = True
        self._active = asyncio.current_task()
        try:
            kind = message.get("kind")
            if not isinstance(kind, str) or kind not in ("prepare", "consume", "cancel"):
                raise FrameError()
            frame = encode_frame(message)
            if loop.time() >= deadline:
                raise FrameError()
            async with asyncio.timeout_at(deadline):
                await loop.sock_sendall(self._socket, frame)
                header = await self._read_exact(4)
                payload = await self._read_exact(frame_body_size(header))
                response = decode_frame(header + payload)
            expected = {
                "prepare": ("prepared", "overflow"),
                "consume": ("result",),
                "cancel": ("cancelled",),
            }
            if (
                self._closed
                or loop.time() >= deadline
                or response["kind"] not in expected[kind]
            ):
                raise FrameError()
            return response
        except (OSError, TimeoutError, ValueError):
            self.close()
            raise FrameError() from None
        except BaseException:
            self.close()
            raise
        finally:
            self._active = None
            self._busy = False
