"""One connected screen: its own queue and sender, so a screen that stops reading never makes Basil wait.

Every event used to wait for each HUD's websocket send, so one frozen phone or tablet stalled voice, reminders and
replies (research/audit-2026-11-30.md, R1). Now `send` only queues. A screen whose queue fills, or whose send takes
too long, is dropped; the HUD reconnects and gets a fresh state.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from .brand import said

log = logging.getLogger(__name__)

QUEUE_LIMIT = 1000  # messages waiting for one screen; replies stream word by word, so bursts are normal
SEND_TIMEOUT = 10.0  # seconds one message may take before the screen counts as gone


class Screen:
    def __init__(self, ws: Any, abort: Callable[[], None], limit: int = QUEUE_LIMIT,
                 timeout: float = SEND_TIMEOUT) -> None:
        self.ws = ws
        self.dropped = False
        self._abort = abort
        self._timeout = timeout
        self._queue: asyncio.Queue[str] = asyncio.Queue(limit)
        self._task = asyncio.get_running_loop().create_task(self._run(), name="screen-sender")

    def send(self, message: str) -> None:
        """Queue a message. Never waits."""
        if self.dropped:
            return
        try:
            self._queue.put_nowait(message)
        except asyncio.QueueFull:
            self._drop("too many messages waiting")

    async def _run(self) -> None:
        while True:
            message = await self._queue.get()
            try:
                await asyncio.wait_for(self.ws.send_str(said(message)), self._timeout)
            except TimeoutError:
                self._drop("it stopped reading")
                return
            except Exception as exc:  # noqa: BLE001 - a dead sender would leave a screen silently stuck
                self._drop(type(exc).__name__)
                return

    def _drop(self, why: str) -> None:
        if self.dropped:
            return
        log.warning("dropping a screen: %s", why)
        self.close()
        self._abort()  # a close handshake would wait on the same full buffer

    def close(self) -> None:
        self.dropped = True
        self._task.cancel()
