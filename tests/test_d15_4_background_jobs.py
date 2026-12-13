"""D15-4: work started in the background stops with Basil instead of running on after it."""
from __future__ import annotations

import asyncio
import time
from typing import Any

from basil import surround as sur
from basil.voice.local_mic import LocalMicListener
from tests.test_surround import GOOD, FakeProc


async def test_a_relay_still_starting_never_starts_after_basil_stopped(db) -> None:  # type: ignore[no-untyped-def]
    gate = asyncio.Event()
    procs: list[FakeProc] = []

    async def slow_spawn(argv: list[str], cwd: str, log_path: Any) -> FakeProc:
        await gate.wait()  # Windows taking its time to start the relay
        procs.append(FakeProc(GOOD))
        return procs[-1]

    s = sur.Surround(db, spawn=slow_spawn, platform="win32")
    s._set_on(True)
    s.start()  # Basil just started and surround was on: the relay comes back in the background
    await asyncio.sleep(0.01)
    await s.stop()  # Basil stops before the relay is up
    gate.set()
    await asyncio.sleep(0.05)
    assert [p for p in procs if p.returncode is None] == []  # no relay left playing with Basil gone
    assert s.on  # the switch stays where the user left it


class SlowPipeline:
    def __init__(self) -> None:
        self.cut_short = False
        self.began = asyncio.Event()

    async def interrupt(self, room: str) -> None:
        self.began.set()
        try:
            await asyncio.sleep(30)  # a speaker that takes its time to go quiet
        except asyncio.CancelledError:
            self.cut_short = True
            raise


async def test_stopping_the_mic_stops_its_barge_in() -> None:
    pipeline = SlowPipeline()
    mic = LocalMicListener(pipeline)
    mic._loop = asyncio.get_running_loop()
    mic._woke_at = time.monotonic()
    mic._talking_since = lambda: 0.0  # type: ignore[method-assign]  # Basil was mid-sentence when "hey basil" came
    mic._music_near = lambda: False  # type: ignore[method-assign]
    mic._chime = lambda: None  # type: ignore[method-assign]
    mic._stop_for_wake()
    await asyncio.wait_for(pipeline.began.wait(), 2)
    await mic.stop()
    assert pipeline.cut_short  # stopped with the mic, not left running
