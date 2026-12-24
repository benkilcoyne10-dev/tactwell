"""Is the user in the middle of talking to Basil? Asked before a planned restart.

A planned restart must not cut off an answer in progress. Every turn the user starts, typed or spoken, is counted here
while it
runs; ``/api/ping`` reports it, and ``python -m basil.supervise wait-quiet`` (and ``restart``) waits on it.
"""
from __future__ import annotations

import time
from contextlib import contextmanager
from typing import Any, Callable, Iterator


class Busy:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self.turns = 0  # the user's turns being answered right now
        self._last: float | None = None  # when he last said something to Basil, or a reply to him ended

    def touch(self) -> None:
        self._last = self._clock()

    @contextmanager
    def turn(self) -> Iterator[None]:
        self.turns += 1
        self.touch()
        try:
            yield
        finally:
            self.turns -= 1
            self.touch()

    def state(self) -> dict[str, Any]:
        """{"turns": replies in progress, "idle_s": seconds since the user last talked to Basil, None if not since start}."""
        return {"turns": self.turns, "idle_s": None if self._last is None else round(self._clock() - self._last, 1)}
