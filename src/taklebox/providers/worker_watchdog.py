"""Independent parent polling of a trusted nonblocking cleanup policy."""

import asyncio

from taklebox.providers.worker_supervision import CleanupState, CleanupSupervisor

POLL_SECONDS = 0.02


async def watch_cleanup(supervisor: CleanupSupervisor) -> CleanupState:
    """Poll on the owner event loop without waiting for worker output.

    Callers must retain the task until terminal, including when work is
    cancelled. Cancelling the watcher begins disposal but cannot prove it;
    owner must retain responsibility and resume observation of the same
    supervisor. No deadline is renewed. Event-loop stalls and blocking OS
    drivers are not contained by this helper.
    """
    try:
        while True:
            state = supervisor.poll()
            if state in (CleanupState.CLEAN, CleanupState.BLOCKED):
                return state
            await asyncio.sleep(POLL_SECONDS)
    except BaseException:
        supervisor.stop()
        raise
