"""Barge-in: talking over Basil stops playback and drops the rest of a reply still being spoken."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from basil.events import EventBus
from basil.voice.streaming import SentenceSpeaker


class FakeSpeakers:
    supports_queue = True

    def __init__(self, bus: Any) -> None:
        self.bus = bus
        self.spoken: list[str] = []
        self.stops: list[Any] = []

    async def speak(self, room: Any, text: str, audio: Any, mime: str, queue: bool = False, **kw: Any) -> dict:
        self.spoken.append(text)
        return {}

    async def stop(self, room: Any = None) -> None:
        self.stops.append(room)
        await self.bus.publish("speaker.stop", {"room": room})


class SlowTTS:
    name = "fake"

    async def render(self, text: str) -> Any:
        await asyncio.sleep(0.01)
        return SimpleNamespace(text=text, audio=b"RIFF", mime="audio/wav")


async def test_interrupt_stops_and_drops_the_rest_of_the_reply() -> None:
    from basil.voice.pipeline import VoicePipeline

    bus = EventBus()
    speakers = FakeSpeakers(bus)
    seen: list[str] = []
    bus.subscribe("voice.interrupted", lambda e: seen.append(e.topic))  # type: ignore[arg-type,return-value]
    pipe = VoicePipeline.__new__(VoicePipeline)  # only interrupt() is exercised; no STT/TTS/brain needed
    pipe.bus, pipe.speakers = bus, speakers
    streamer = SentenceSpeaker(bus, SlowTTS(), speakers, "living_room", "voice:living_room").start()
    await bus.publish("brain.text", {"session": "voice:living_room",
                                     "delta": "The first sentence is long enough to go out alone. "})
    await asyncio.sleep(0.05)
    assert speakers.spoken == ["The first sentence is long enough to go out alone."]
    assert await pipe.interrupt() == {"stopped": True}
    await bus.publish("brain.text", {"session": "voice:living_room",
                                     "delta": "Second sentence that the user talked over. Third one too. "})
    await streamer.finish()
    assert speakers.spoken == ["The first sentence is long enough to go out alone."] and speakers.stops == [None]
    assert streamer.cancelled and seen == ["voice.interrupted"]


async def test_route(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await app.start()
    try:
        async with TestClient(TestServer(create_app(app))) as client:
            resp = await client.post("/api/voice/interrupt", json={})
            assert resp.status == 200 and (await resp.json()) == {"stopped": True}
    finally:
        await app.stop()
