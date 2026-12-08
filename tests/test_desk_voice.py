"""Basil at this PC ("Sound coming from this PC to edifer right now not desk mic").

What the user starts at the PC itself (the HUD here: Talk, "Read it to me", the briefing) comes out of its speakerphone like an
answer to the PC mic; the main speaker keeps Spotify and the announcements nobody asked for. And Spotify on the main speaker
goes down while Basil answers and while the user answers him, so neither talks over a song.
"""
from __future__ import annotations

import asyncio
import io
import time
import wave
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from basil.events import EventBus
from basil.hal.simulator import ASKED_AT_PC, SimulatedSpeakers
from basil.voice.local_mic import LocalMicListener
from basil.voice.pipeline import INVITED_EXTRA_S, VoicePipeline
from basil.voice.streaming import THINK_DUCK_S, SentenceSpeaker
from basil.voice.tts import Speech


def _wav(seconds: float, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(rate * seconds))
    return buf.getvalue()


async def _settle(done: Any, tries: int = 100) -> None:
    for _ in range(tries):
        if done():
            return
        await asyncio.sleep(0.02)


class Duck:
    """Spotify's prepare()/duck(seconds), recorded."""

    def __init__(self) -> None:
        self.calls: list[Any] = []

    async def prepare(self) -> None:
        self.calls.append("prepare")

    async def duck(self, seconds: float) -> None:
        self.calls.append(round(float(seconds), 1))

    def longest(self) -> float:
        return max((c for c in self.calls if c != "prepare"), default=0.0)


class WavTTS:
    name = "kokoro"

    async def render(self, text: str) -> Speech:
        return Speech(text, text, _wav(0.4), "audio/wav")


class QueueSpeakers:
    supports_queue = True

    def __init__(self) -> None:
        self.spoken: list[str] = []

    async def speak(self, room: Any, text: str, audio: Any = None, mime: str = "audio/wav", queue: bool = False,
                    client: Any = None, **kw: Any) -> dict[str, Any]:
        self.spoken.append(text)
        return {"spoken": True}

    async def stop(self, room: Any = None) -> None:
        return None


class StreamingBrain:
    """Writes its reply onto the bus in pieces, the way Claude streams it."""

    available = True

    def __init__(self, bus: EventBus, reply: str) -> None:
        self.bus, self.reply = bus, reply

    async def ask(self, text: str, session: str, source: str, room: str) -> Any:
        for i in range(0, len(self.reply), 9):
            await self.bus.publish("brain.text", {"session": session, "delta": self.reply[i:i + 9]})
        return SimpleNamespace(text=self.reply)


def _desk_speakers(bus: EventBus) -> tuple[SimulatedSpeakers, list[str]]:
    spk = SimulatedSpeakers(bus)
    spk.conversation_device = "desk mic"
    spk.local_fn = lambda: {"name": "desk speaker D12"}  # the main speaker on Bluetooth, as on this PC
    played: list[str] = []
    spk._play_on = lambda clip, name, *a: played.append(name)  # type: ignore[assignment]
    spk._play = lambda clip: played.append("desk speaker")  # type: ignore[assignment]
    return spk, played


@pytest.mark.asyncio
async def test_what_owner_starts_at_this_pc_plays_on_its_desk_mic() -> None:
    bus = EventBus()
    events: list[dict[str, Any]] = []
    bus.subscribe("speaker.play", lambda e: events.append(e.data))  # type: ignore[arg-type,return-value]
    spk, played = _desk_speakers(bus)
    token = ASKED_AT_PC.set(True)
    try:
        await spk.speak(None, "Here's what I did overnight.", audio=_wav(1.0))  # "Read it to me" on the HUD here
    finally:
        ASKED_AT_PC.reset(token)
    await _settle(lambda: played)
    assert played == ["desk mic"] and spk.conv_until > time.monotonic()  # the PC mic knows he's talking there
    assert events[0]["local"] is True and events[0]["audio_b64"] is None  # no HUD plays it a second time
    await spk.speak(None, "Dinner's ready.", audio=_wav(1.0))  # an announcement nobody asked for: also the speakerphone
    await _settle(lambda: len(played) == 2)
    assert played == ["desk mic", "desk mic"]


@pytest.mark.asyncio
async def test_read_it_to_me_at_this_pc_comes_out_of_the_desk_mic(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await app.start()
    try:
        spk, played = _desk_speakers(app.bus)
        spk.rooms = app.hardware.speakers.rooms
        app.hardware.speakers = app.voice.speakers = spk
        app.voice.tts = WavTTS()  # type: ignore[assignment]
        async with TestClient(TestServer(create_app(app))) as client:  # a browser on this PC
            resp = await client.post("/api/say", json={"text": "Here's the night: 48 upgrades."})
            assert resp.status == 200, await resp.text()
        await _settle(lambda: played)
        assert played == ["desk mic"] and ASKED_AT_PC.get() is False
    finally:
        await app.stop()


@pytest.mark.asyncio
async def test_a_streamed_answer_turns_the_music_down_while_basil_talks() -> None:
    """Only "hey basil" and "Yes?" lowered Spotify; every streamed answer played on the speakerphone over the
    song at full volume."""
    bus, duck, speakers = EventBus(), Duck(), QueueSpeakers()
    s = SentenceSpeaker(bus, WavTTS(), speakers, "living_room", "voice:living_room")
    s.duck = duck
    s.start()
    reply = "Morning, the user. Readiness is 81 and it's thirty-three and grey out there. A decent start for church."
    for i in range(0, len(reply), 9):
        await bus.publish("brain.text", {"session": "voice:living_room", "delta": reply[i:i + 9]})
    await s.finish()
    await _settle(lambda: len(duck.calls) >= 3)
    assert duck.calls[:2] == ["prepare", THINK_DUCK_S]  # down while he thinks
    assert len([c for c in duck.calls[2:] if c != "prepare"]) == s.played  # kept down for each sentence he hands over
    assert s.remaining() <= 0.4 * s.played + 0.1


@pytest.mark.asyncio
async def test_a_question_keeps_the_music_down_and_the_window_open_for_owners_answer() -> None:
    bus, duck = EventBus(), Duck()
    now = [1000.0]
    brain = StreamingBrain(bus, "Two more nights and you're in a real bed. How are you getting around?")
    pipe = VoicePipeline(bus, brain, None, WavTTS(), QueueSpeakers(), time_fn=lambda: now[0], follow_up_s=8.0)
    pipe.duck = duck
    result = await pipe.handle_text("hey basil it was fine", room="living_room")
    assert result.handled_by == "brain"
    await _settle(lambda: duck.longest() >= 8.0 + INVITED_EXTRA_S)
    assert duck.longest() >= 8.0 + INVITED_EXTRA_S  # the song stays down until his answer had its chance
    assert pipe._awake_until["living_room"] >= now[0] + 8.0 + INVITED_EXTRA_S

    plain, duck2 = VoicePipeline(bus, StreamingBrain(bus, "It's 7:24."), None, WavTTS(), QueueSpeakers(),
                                 time_fn=lambda: now[0], follow_up_s=8.0), Duck()
    plain.duck = duck2
    await plain.handle_text("hey basil what time is it", room="office")
    await asyncio.sleep(0.05)
    assert 0 < duck2.longest() < 8.0  # down while he talks only: nothing was asked
    assert now[0] + 8.0 <= plain._awake_until["office"] < now[0] + 8.0 + INVITED_EXTRA_S


def test_the_follow_up_window_starts_when_basils_voice_stops() -> None:
    """The 8 s window began when the last sentence was handed over, so after a long answer the user had about two
    seconds left to start talking. It runs from the end of what the speakerphone still has to play."""
    pipe = VoicePipeline.__new__(VoicePipeline)
    pipe.follow_up_s, pipe._awake_until, pipe.duck = 8.0, {}, None
    pipe._time = lambda: 1000.0
    out = SimpleNamespace(conv_until=time.monotonic() + 6.0)  # six more seconds of his voice queued on the speakerphone
    pipe._listen_after("living_room", "Your next class is at nine.", out)
    assert 1000.0 + 8.0 + 5.5 < pipe._awake_until["living_room"] <= 1000.0 + 8.0 + 6.0
    assert pipe._speaking_left(SimpleNamespace(conv_until=time.monotonic() - 3)) == 0.0  # long done
    assert pipe._speaking_left(object()) == 0.0  # a HUD or the phone: nothing to wait for here


class TalkingVAD:
    """The user starts talking on the second chunk and is still talking on the third."""

    def __init__(self) -> None:
        self.speaking = False
        self.chunks = 0

    def feed(self, chunk: np.ndarray) -> list[np.ndarray]:
        self.chunks += 1
        self.speaking = self.chunks >= 2
        return []


@pytest.mark.asyncio
async def test_owners_answer_keeps_the_music_down_while_he_talks() -> None:
    duck = Duck()
    p = SimpleNamespace(duck=duck, _awake_until={"living_room": time.time() + 5}, _time=time.time,
                        _last_reply={"living_room": "How are you getting around?"},  # Basil asked him something
                        speakers=SimpleNamespace(busy_until=0.0, conv_until=0.0))
    mic = LocalMicListener(p, room="living_room", vad=TalkingVAD(), wake_gate=None)  # type: ignore[arg-type]
    mic._loop = asyncio.get_running_loop()
    for _ in range(3):
        await mic.feed(np.zeros(1600, dtype=np.float32))
    await _settle(lambda: len(duck.calls) >= 2)
    assert duck.calls == ["prepare", LocalMicListener.DUCK_FOR_S]  # once, when he started

    # after an answer that asked nothing, talk in the room leaves the song alone
    told = Duck()
    r = SimpleNamespace(duck=told, _awake_until={"living_room": time.time() + 5}, _time=time.time,
                        _last_reply={"living_room": "It's 7:24."}, speakers=SimpleNamespace(busy_until=0.0, conv_until=0.0))
    mic3 = LocalMicListener(r, room="living_room", vad=TalkingVAD(), wake_gate=None)  # type: ignore[arg-type]
    mic3._loop = asyncio.get_running_loop()
    for _ in range(3):
        await mic3.feed(np.zeros(1600, dtype=np.float32))
    await asyncio.sleep(0.05)
    assert told.calls == []

    outside = Duck()
    q = SimpleNamespace(duck=outside, _awake_until={}, _time=time.time,
                        speakers=SimpleNamespace(busy_until=0.0, conv_until=0.0))
    mic2 = LocalMicListener(q, room="living_room", vad=TalkingVAD(), wake_gate=None)  # type: ignore[arg-type]
    mic2._loop = asyncio.get_running_loop()
    for _ in range(3):
        await mic2.feed(np.zeros(1600, dtype=np.float32))
    await asyncio.sleep(0.05)
    assert outside.calls == []  # room talk outside a conversation leaves the music alone


# shared with other voice tests (the public export keeps this file)
class Judge:
    """The brain, with the small model's "was that meant for Basil?" scripted."""

    available = True

    def __init__(self, verdict: str) -> None:
        self.verdict, self.asked = verdict, []
        self.client = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    async def _create(self, **kw: Any) -> Any:
        self.asked.append((kw["system"], kw["messages"][0]["content"]))
        return SimpleNamespace(content=[SimpleNamespace(text=self.verdict)], usage=None)

    async def ask(self, text: str, session: str, source: str, room: str) -> Any:
        return SimpleNamespace(text="Sure.")


class Heard:
    def __init__(self, text: str) -> None:
        self.text = text

    async def transcribe(self, audio: bytes) -> str:
        return self.text
