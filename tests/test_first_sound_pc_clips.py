"""Faster first sound (BASIL_FAST_FIRST_SOUND): answers played on this PC's own speakers (BASIL_LOCAL_PLAYBACK) are
spoken clip by clip as the reply is written, like the HUD's, instead of waiting for the whole reply. The clips play
one after another on one player thread, in order."""
from __future__ import annotations

import asyncio
import io
import threading
import wave

from basil.events import EventBus
from basil.hal.simulator import SimulatedSpeakers
from basil.voice.streaming import SentenceSpeaker
from basil.voice.tts import Speech


def _wav() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(b"\0\0" * 1600)
    return buf.getvalue()


class _TTS:
    name = "piper"

    async def render(self, text: str) -> Speech:
        return Speech(text, text, _wav(), "audio/wav")


async def _say(bus: EventBus, text: str) -> None:
    for i in range(0, len(text), 7):
        await bus.publish("brain.text", {"session": "voice:office", "delta": text[i:i + 7]})


async def test_the_first_sentence_plays_on_this_pc_before_the_reply_is_written(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_FAST_FIRST_SOUND", raising=False)
    bus = EventBus()
    speakers = SimulatedSpeakers(bus, rooms=["office"], local_playback=True)
    assert not speakers.supports_queue  # switched off: the whole reply, said once it's written (as before)
    monkeypatch.setenv("BASIL_FAST_FIRST_SOUND", "1")
    assert speakers.supports_queue
    played: list[bytes] = []
    threads: set[str] = set()

    def play(clip: bytes) -> None:
        played.append(clip)
        threads.add(threading.current_thread().name)

    speakers._play = play
    streamer = SentenceSpeaker(bus, _TTS(), speakers, "office", "voice:office").start()
    await _say(bus, "Morning. Both doors are locked and the garage is closed, so the house is buttoned up. ")
    for _ in range(200):
        if played:
            break
        await asyncio.sleep(0.01)
    assert played  # heard while the reply is still being written
    assert not streamer._closed
    await _say(bus, "It's sixty-eight inside. Want the briefing?")
    await streamer.finish()
    for _ in range(200):
        if len(played) == len(streamer.chunks):
            break
        await asyncio.sleep(0.01)
    assert len(played) == len(streamer.chunks) >= 2
    assert len(threads) == 1 and next(iter(threads)).startswith("basil-pc-clips")  # in order, one at a time
    await speakers.stop("office")
    assert speakers._local is None  # a stop drops what hasn't played yet
