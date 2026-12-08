"""The "meant for me?" check fails closed (Dec 7, fix list item 1).

Dec 7: DNS was out for about an hour. The follow-up check couldn't reach its model, and every line of room talk in a
follow-up window counted as the user's ("as before"), so Basil answered talk that wasn't for him. When the check can't run
(no brain, brain offline, the call fails or times out, or no word comes back), words without "hey basil" are dropped
unless they answer Basil's own question or come right after a wake the mic was sure of.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from basil.events import EventBus
from basil.voice.pipeline import VoicePipeline
from tests.test_desk_voice import QueueSpeakers, WavTTS
from tests.test_desk_voice import Heard, Judge

ROOM = "living_room"
ROOM_TALK = ["I think we should have pasta for dinner tonight.", "What about tomorrow?", "tell her I'm on my way",
             "Did you feed the dog?", "Can you pass the remote?"]


class Down(Judge):
    """The brain, with its check model unreachable (DNS out): every call raises."""

    def __init__(self, error: BaseException) -> None:
        super().__init__("basil")
        self.error = error

    async def _create(self, **kw: Any) -> Any:
        self.asked.append((kw["system"], kw["messages"][0]["content"]))
        raise self.error


class Blank(Judge):
    """The check ran, but no word came back (cut short while thinking)."""

    async def _create(self, **kw: Any) -> Any:
        self.asked.append((kw["system"], kw["messages"][0]["content"]))
        return SimpleNamespace(content=[SimpleNamespace(type="thinking", thinking="")], usage=None)


class Offline(Judge):
    available = False


def _pipe(brain: Any) -> VoicePipeline:
    pipe = VoicePipeline(EventBus(), brain, Heard(""), WavTTS(), QueueSpeakers())
    pipe.duck = SimpleNamespace(playing_on_pc=lambda: False)  # no song: the everyday (non-strict) checks
    pipe._awake_until[ROOM] = pipe._time() + 8  # inside the follow-up window after Basil's answer
    pipe._last_reply[ROOM] = "It's 34 and overcast."
    return pipe


BRAINS = {
    "no brain": lambda: None,
    "brain offline": lambda: Offline("basil"),
    "check timed out": lambda: Down(asyncio.TimeoutError()),
    "check failed (DNS)": lambda: Down(OSError("getaddrinfo failed")),
    "no word back": lambda: Blank("basil"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("why", list(BRAINS))
async def test_room_talk_is_not_answered_when_the_check_cant_run(why: str) -> None:
    for words in ROOM_TALK:
        pipe = _pipe(BRAINS[why]())
        assert not await pipe.addressed(words, ROOM), f"{why}: answered {words!r}"
        pipe = _pipe(BRAINS[why]())
        assert not await pipe.addressed(words, ROOM, fresh=True), f"{why}: answered a fresh wake's {words!r}"


@pytest.mark.asyncio
@pytest.mark.parametrize("why", list(BRAINS))
async def test_the_ways_that_are_clearly_his_still_answer_when_the_check_cant_run(why: str) -> None:
    pipe = _pipe(BRAINS[why]())
    assert await pipe.addressed("hey basil turn on the lamp", ROOM)  # named him
    pipe._last_reply[ROOM] = "Red or blue?"
    assert await pipe.addressed("the blue one", ROOM)  # answering his question
    pipe._last_reply[ROOM] = "It's 34 and overcast."
    assert await pipe.addressed("what about tomorrow", ROOM, lenient=True)  # right after a sure wake
    pipe.open_lenient(ROOM, 5)
    assert await pipe.addressed("what about tomorrow", ROOM)  # the seconds after one


@pytest.mark.asyncio
async def test_twenty_room_talk_clips_with_dns_out_none_answered_and_hey_basil_still_works() -> None:
    """The finding's own check: DNS blocked, 20 room-talk clips with no wake word: 0 answered; 10 "hey basil": 10."""
    brain = Down(OSError("getaddrinfo failed"))
    answered = 0
    for i in range(20):
        pipe = _pipe(brain)
        answered += await pipe.addressed(ROOM_TALK[i % len(ROOM_TALK)], ROOM)
    assert answered == 0
    named = 0
    for i in range(10):
        pipe = _pipe(brain)
        named += await pipe.addressed(f"hey basil set a timer for {i + 1} minutes", ROOM)
    assert named == 10
