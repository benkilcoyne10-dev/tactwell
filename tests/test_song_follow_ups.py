"""Song lines in the follow-up window, and where Basil thinks the user is (Nov 29, 13:46-13:55).

The user, at his desk upstairs with the desk speaker playing beside the desk mic: "It did not recognize where it was coming from and
is now picking up lyrics". Right after his "This is a test of your voice capabilities." the follow-up check took six
lines of the song ("Oh, everything is an eye.", "Where's the case we used to be?") and two clips with no words for
The user answering, and Basil answered them; and Basil told him he was "coming through clearly on the living room speaker".
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from basil.events import EventBus
from basil.integrations.spotify import Spotify
from basil.voice.pipeline import (ADDRESSED_RULES, ADDRESSED_RULES_SONG, CURRENT_CLIENT, WAKE_CHECK_SONG,
                                  VoicePipeline, heard_at)
from tests.test_desk_voice import QueueSpeakers, WavTTS
from tests.test_desk_voice import Heard, Judge


class Song:
    """Spotify as the voice checks see it: is a song on DESKPC right now?"""

    def __init__(self, playing: bool) -> None:
        self.playing = playing

    def playing_on_pc(self) -> bool:
        return self.playing


class StopCounter(QueueSpeakers):
    def __init__(self) -> None:
        super().__init__()
        self.stops = 0

    async def stop(self, room: Any = None) -> None:
        self.stops += 1


def _pipe(judge: Any, words: str, song: bool, speakers: Any = None) -> VoicePipeline:
    pipe = VoicePipeline(EventBus(), judge, Heard(words), WavTTS(), speakers or QueueSpeakers())
    pipe.duck = Song(song)
    pipe._awake_until["living_room"] = pipe._time() + 8  # inside the follow-up window after Basil's answer
    return pipe


@pytest.mark.asyncio
async def test_a_clip_with_no_words_never_answers_or_cuts_basil_off() -> None:
    judge, speakers = Judge("basil"), StopCounter()
    pipe = _pipe(judge, "", song=True, speakers=speakers)
    result = await pipe.handle_audio(b"RIFF clip", room="living_room", require_wake=True, implicit=True)
    assert result.handled_by == "ignored" and judge.asked == [] and speakers.stops == 0
    pipe.stt = Heard(" ... ")
    assert (await pipe.handle_audio(b"RIFF clip", room="living_room", require_wake=True, implicit=True)).handled_by \
        == "ignored" and judge.asked == []


@pytest.mark.asyncio
async def test_with_a_song_on_a_follow_up_is_checked_strictly_even_after_a_question() -> None:
    judge = Judge("other")
    pipe = _pipe(judge, "Oh, everything is an eye.", song=True)
    pipe._last_reply["living_room"] = "Sounds good. What would you like to test first?"
    result = await pipe.handle_audio(b"RIFF clip", room="living_room", require_wake=True, implicit=True)
    assert result.handled_by == "ignored"
    assert judge.asked[0][0] == ADDRESSED_RULES_SONG and "What would you like to test first?" in judge.asked[0][1]
    assert pipe._awake_until.get("living_room", 0) == 0  # not his: what comes next needs "hey basil"


@pytest.mark.asyncio
async def test_with_a_song_on_owner_still_gets_his_answer() -> None:
    judge = Judge("basil")
    pipe = _pipe(judge, "Go with the blue one tonight.", song=True)
    pipe._last_reply["living_room"] = "Red or blue?"
    result = await pipe.handle_audio(b"RIFF clip", room="living_room", require_wake=True, implicit=True)
    assert result.handled_by == "brain" and judge.asked[0][0] == ADDRESSED_RULES_SONG


@pytest.mark.asyncio
async def test_without_a_song_nothing_changes() -> None:
    judge = Judge("other")
    pipe = _pipe(judge, "the second one", song=False)
    pipe._last_reply["living_room"] = "Which one, the first or the second?"
    assert await pipe.addressed("the second one", "living_room") and judge.asked == []  # his question: answered
    pipe._last_reply["living_room"] = "It's 7:24."
    assert not await pipe.addressed("tell her I'm on my way", "living_room")
    assert judge.asked[0][0] == ADDRESSED_RULES


@pytest.mark.asyncio
async def test_a_wake_over_a_song_and_a_judge_that_cant_be_reached() -> None:
    judge = Judge("other")
    pipe = _pipe(judge, "Hey baby, I'm yours tonight.", song=True)
    assert not await pipe.addressed("Hey baby, I'm yours tonight.", "living_room", fresh=True)
    assert judge.asked[0][0] == WAKE_CHECK_SONG

    async def slow(**kw: Any) -> Any:
        raise asyncio.TimeoutError

    judge.client = SimpleNamespace(messages=SimpleNamespace(create=slow))
    pipe._last_reply["living_room"] = "It's 7:24."
    assert not await pipe.addressed("What's going on?", "living_room")  # over a song: not answered unchecked
    pipe.duck = Song(False)
    assert not await pipe.addressed("What's going on?", "living_room")  # no song: still not answered unchecked (Dec 7)
    assert await pipe.addressed("What's going on?", "living_room", lenient=True)  # right after a sure wake: answered


def test_spotify_says_a_song_is_on_this_pc_from_what_it_last_saw() -> None:
    sp = Spotify.__new__(Spotify)
    now = [1000.0]
    sp._time = lambda: now[0]
    sp._player = (995.0, {"is_playing": True, "device": {"type": "Computer", "id": "deskpc"}})
    assert sp.playing_on_pc()
    sp._player = (995.0, {"is_playing": False, "device": {"type": "Computer", "id": "deskpc"}})
    assert not sp.playing_on_pc()
    sp._player = (995.0, {"is_playing": True, "device": {"type": "Smartphone", "id": "pixel"}})
    assert not sp.playing_on_pc()  # on his phone: not in the house's speakers
    sp._player = (995.0, {"is_playing": True, "device": {"type": "Computer", "id": "deskpc"}})
    now[0] = 995.0 + 400
    assert not sp.playing_on_pc()  # too old to trust
    sp._player = (0.0, None)
    assert not sp.playing_on_pc()


def test_basil_knows_the_desk_from_the_living_room() -> None:
    from basil.hal.simulator import ASKED_AT_PC, PC_MIC_CLIENT

    token = CURRENT_CLIENT.set(PC_MIC_CLIENT)
    try:
        assert heard_at("living_room").startswith("the user's desk upstairs")
    finally:
        CURRENT_CLIENT.reset(token)
    token = ASKED_AT_PC.set(True)  # the HUD's Talk button on this PC
    try:
        assert heard_at("living_room").startswith("the user's desk upstairs")
    finally:
        ASKED_AT_PC.reset(token)
    assert "downstairs living room" in heard_at("tablet")
    assert heard_at("phone").startswith("the user's phone")
    assert heard_at("kitchen") == "kitchen" and heard_at(None) == ""
