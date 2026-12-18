"""A transcription that never returns must not leave the desk mic silently deaf."""

import asyncio
import time

import numpy as np

from basil.voice.local_mic import LocalMicListener


def _mic(told):
    mic = LocalMicListener(object())  # type: ignore[arg-type]
    mic.notice = told.append
    return mic


def _chunk(n):
    return np.full(4, n, dtype=np.float32)


def test_a_backed_up_mic_keeps_only_the_newest_and_says_so_once():
    told: list[str] = []
    mic = _mic(told)
    mic._took_at = time.monotonic() - mic.STUCK_S - 1
    for n in range(mic.QUEUE_MAX + 20):
        mic._enqueue(_chunk(n))
    assert mic._queue.qsize() == mic.QUEUE_MAX
    assert mic._queue.get_nowait()[0] == 20  # the oldest 20 went
    assert len(told) == 1 and "stuck" in told[0]


def test_a_short_backlog_says_nothing():
    told: list[str] = []
    mic = _mic(told)
    mic._took_at = time.monotonic()  # a normal transcription of a few seconds
    for n in range(mic.QUEUE_MAX + 20):
        mic._enqueue(_chunk(n))
    assert mic._queue.qsize() == mic.QUEUE_MAX and not told


async def _unstick():
    told: list[str] = []
    mic = _mic(told)
    fed: list[float] = []

    async def feed(chunk):
        fed.append(float(chunk[0]))
        return []

    mic.feed = feed  # type: ignore[method-assign]
    mic._stuck_told = True
    mic._enqueue(_chunk(1))
    task = asyncio.create_task(mic._run())
    await asyncio.sleep(0.01)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert fed == [1.0] and not mic._stuck_told
    assert told == ["The desk mic is working again: I can hear you."]


def test_it_says_when_listening_resumes():
    asyncio.run(_unstick())
