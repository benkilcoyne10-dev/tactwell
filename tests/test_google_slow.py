"""A stalled Google call never holds up other thread work (research/audit-2026-11-30.md, R10). Slow fakes only."""

from __future__ import annotations

import asyncio
import threading

from basil.integrations.google import GoogleWorkspace


async def test_stalled_calls_queue_on_their_own_thread_one_at_a_time() -> None:
    google = GoogleWorkspace("none.json", "none-token.json")
    release = threading.Event()
    started: list[int] = []

    def slow(i: int) -> int:
        started.append(i)
        release.wait(5)
        return i

    calls = [asyncio.create_task(google._call(slow, i)) for i in range(40)]  # more than the shared pool holds
    try:
        assert await asyncio.wait_for(asyncio.to_thread(lambda: "heard"), 1) == "heard"
        for _ in range(200):  # Google's thread may take a moment to pick up the first call
            if started:
                break
            await asyncio.sleep(0.01)
        assert started == [0]  # the other 39 wait their turn without a thread each
    finally:
        release.set()
    assert await asyncio.gather(*calls) == list(range(40))
