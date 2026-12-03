"""In-process async publish/subscribe event bus.

Topics are dotted strings (``device.changed``, ``brain.text``). Subscribers use
fnmatch patterns (``device.*``, ``*``). Handlers may be sync or async; their
exceptions are logged and never break the publisher.
"""
from __future__ import annotations

import asyncio
import fnmatch
import inspect
import itertools
import logging
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Coroutine

log = logging.getLogger(__name__)

Handler = Callable[["Event"], Any]
_ids = itertools.count(1)


@dataclass
class Event:
    topic: str
    data: dict[str, Any] = field(default_factory=dict)
    ts: float = field(default_factory=time.time)
    id: int = field(default_factory=lambda: next(_ids))

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "topic": self.topic, "ts": self.ts, "data": self.data}


class EventBus:
    def __init__(self, history: int = 500) -> None:
        self._subs: list[tuple[str, Handler]] = []
        self._history: deque[Event] = deque(maxlen=history)
        self._tasks: set[asyncio.Task[Any]] = set()

    def subscribe(self, pattern: str, handler: Handler) -> Callable[[], None]:
        entry = (pattern, handler)
        self._subs.append(entry)

        def unsubscribe() -> None:
            if entry in self._subs:
                self._subs.remove(entry)

        return unsubscribe

    async def publish(self, topic: str, data: dict[str, Any] | None = None) -> Event:
        event = Event(topic=topic, data=dict(data or {}))
        self._history.append(event)
        pending: list[Awaitable[Any]] = []
        for pattern, handler in list(self._subs):
            if not fnmatch.fnmatchcase(topic, pattern):
                continue
            try:
                result = handler(event)
            except Exception:  # noqa: BLE001 - a bad subscriber must not break publishing
                log.exception("event handler failed for %s", topic)
                continue
            if inspect.isawaitable(result):
                pending.append(result)
        if pending:
            results = await asyncio.gather(*pending, return_exceptions=True)
            for item in results:
                if isinstance(item, BaseException):
                    log.error("async event handler failed for %s: %r", topic, item)
        return event

    def spawn(self, coro: Coroutine[Any, Any, Any], name: str | None = None) -> asyncio.Task[Any]:
        """Run a coroutine in the background and keep a reference until it finishes."""
        task = asyncio.get_running_loop().create_task(coro, name=name)
        self._tasks.add(task)

        def _done(t: asyncio.Task[Any]) -> None:
            self._tasks.discard(t)
            if not t.cancelled() and t.exception() is not None:
                log.error("background task %s failed: %r", t.get_name(), t.exception())

        task.add_done_callback(_done)
        return task

    async def drain(self, timeout: float = 10.0) -> None:
        """Wait until every spawned background task (including ones they spawn) has finished."""
        deadline = time.monotonic() + timeout
        while self._tasks:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"{len(self._tasks)} background tasks still running")
            await asyncio.wait(list(self._tasks), timeout=remaining)

    def history(self, pattern: str = "*", limit: int = 100) -> list[Event]:
        items = [e for e in self._history if fnmatch.fnmatchcase(e.topic, pattern)]
        return items[-limit:]

    async def wait_for(
        self,
        pattern: str,
        timeout: float = 5.0,
        predicate: Callable[[Event], bool] | None = None,
    ) -> Event:
        loop = asyncio.get_running_loop()
        future: asyncio.Future[Event] = loop.create_future()

        def handler(event: Event) -> None:
            if not future.done() and (predicate is None or predicate(event)):
                future.set_result(event)

        unsubscribe = self.subscribe(pattern, handler)
        try:
            return await asyncio.wait_for(future, timeout)
        finally:
            unsubscribe()

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
