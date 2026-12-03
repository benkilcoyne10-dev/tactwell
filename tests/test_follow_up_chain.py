"""Background talk that feeds itself (Nov 30, 8:28 PM, request req-20261130-2132-981d).

A TV was on near the PC mic. One stray line passed the follow-up check, which opened an answer; the next line overtook
it, became "what the user had said", and so on for about a minute, with Basil never getting a word out. Once two follow-ups
in a row have been taken without Basil speaking, the next one is checked strictly. Transcripts here are made up.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from basil.voice.pipeline import ADDRESSED_RULES, ADDRESSED_RULES_NOISY, DETACH_ANSWER, VoicePipeline
from basil.voice.wakeword import WakeWordMatcher
from basil.events import EventBus
from tests.test_voice_friction import STT, TTS, CheckingBrain, Speakers

ROOM = "living_room"


class Judge(CheckingBrain):
    """The small model at its most easily fooled: "basil" under the everyday rules, ``strict`` under the strict ones.
    The brain never finishes an answer until ``done`` is set."""

    def __init__(self, strict: str = "other") -> None:
        super().__init__("basil")
        self.rules: list[str] = []
        self.done = asyncio.Event()
        outer = self

        class Messages:
            async def create(self, **kw: Any) -> Any:
                outer.rules.append(kw["system"])
                word = strict if kw["system"] == ADDRESSED_RULES_NOISY else "basil"
                return SimpleNamespace(content=[SimpleNamespace(text=word)], usage=None)

        self.client = SimpleNamespace(messages=Messages())

    async def ask(self, *args: Any, **kw: Any) -> Any:
        self.asked.append(args[0])
        await self.done.wait()
        return SimpleNamespace(text="Here you go.")


def _pipe(judge: Judge, now: list[float]) -> VoicePipeline:
    def tick() -> float:  # a real clock moves: the newest answer starts after it overtook the one before
        now[0] += 0.001
        return now[0]

    pipe = VoicePipeline(EventBus(), judge, STT(""), TTS(), Speakers(), None, None, WakeWordMatcher(), time_fn=tick)
    pipe._last_reply[ROOM] = "It's 8:27."
    pipe._awake_until[ROOM] = now[0] + 8
    return pipe


async def _hear(pipe: VoicePipeline, now: list[float], words: str, implicit: bool = True) -> str:
    pipe.stt = STT(words)
    now[0] += 1.5  # inside the 8 s window all the way through
    token = DETACH_ANSWER.set(True)  # the live PC mic: the answer is worked out on the side
    try:
        return (await pipe.handle_audio(words.encode(), room=ROOM, require_wake=True, implicit=implicit)).handled_by
    finally:
        DETACH_ANSWER.reset(token)


async def _finish(judge: Judge, pipe: VoicePipeline) -> None:
    judge.done.set()
    await asyncio.gather(*pipe.__dict__.get("_answering", set()))
    judge.done.clear()


@pytest.mark.asyncio
async def test_background_talk_cant_keep_the_window_open_by_itself() -> None:
    now, judge = [1000.0], Judge()
    pipe = _pipe(judge, now)
    tv = ["That was my ninth match tonight.", "Honestly I never saw him coming.", "Grab the loot by the door.",
          "You owe me a rematch.", "We should head north."]
    out = [await _hear(pipe, now, line) for line in tv]
    assert out == ["brain", "brain", "ignored", "ignored", "ignored"]
    assert judge.rules == [ADDRESSED_RULES, ADDRESSED_RULES, ADDRESSED_RULES_NOISY]  # one "other" closes the window
    await _finish(judge, pipe)


@pytest.mark.asyncio
async def test_a_question_nobody_heard_doesnt_wave_the_next_line_through() -> None:
    now, judge = [1000.0], Judge()
    pipe = _pipe(judge, now)
    await _hear(pipe, now, "That was my ninth match tonight.")
    await _hear(pipe, now, "Honestly I never saw him coming.")
    pipe._last_reply[ROOM] = "Which match do you mean?"  # written, never spoken
    assert await _hear(pipe, now, "Grab the loot by the door.") == "ignored"
    await _finish(judge, pipe)


@pytest.mark.asyncio
async def test_owners_own_follow_ups_still_get_through() -> None:
    now, judge = [1000.0], Judge(strict="basil")
    pipe = _pipe(judge, now)
    for line in ("My dentist is Tuesday.", "At three in the afternoon.", "Remind me an hour before."):
        assert await _hear(pipe, now, line) == "brain"  # the third is checked strictly and still his
    await _finish(judge, pipe)
    assert await _hear(pipe, now, "And add it to the calendar.") == "brain"  # Basil spoke: everyday rules again
    assert judge.rules[-1] == ADDRESSED_RULES
    await _finish(judge, pipe)


@pytest.mark.asyncio
async def test_hey_basil_starts_the_count_again() -> None:
    now, judge = [1000.0], Judge()
    pipe = _pipe(judge, now)
    await _hear(pipe, now, "That was my ninth match tonight.")
    await _hear(pipe, now, "Honestly I never saw him coming.")
    await _hear(pipe, now, "Hey Basil, what's on tomorrow?", implicit=False)
    await _hear(pipe, now, "And the day after that?")
    assert judge.rules[-1] == ADDRESSED_RULES
    await _finish(judge, pipe)
