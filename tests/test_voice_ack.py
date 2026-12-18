"""A slow tool round gets a short acknowledgment, from a clip rendered once; a quick one, or a stopped one, doesn't."""
from __future__ import annotations

import asyncio
import time

import pytest

from basil.events import EventBus
from basil.voice import streaming
from basil.voice.streaming import ACK, SentenceSpeaker
from tests.test_streaming_speech import FakeSpeakers, FakeTTS, _stream

S = "voice:office"


@pytest.fixture(autouse=True)
def quick(monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(streaming, "ACK_AFTER_S", 0.05)
    streaming._ACK_CLIPS.clear()


async def _turn(bus: EventBus, tts: FakeTTS, speakers: FakeSpeakers, wait: float) -> list[str]:
    s = SentenceSpeaker(bus, tts, speakers, "office", S).start()
    started = time.perf_counter()
    await bus.publish("brain.tool_call", {"session": S, "id": "1", "name": "calendar_events", "input": {}})
    assert time.perf_counter() - started < 0.04  # the tool never waits for the acknowledgment
    await asyncio.sleep(wait)  # the tool runs, then the second round of the model
    await bus.publish("brain.tool_end", {"session": S, "id": "1", "name": "calendar_events", "ok": True})
    await _stream(bus, S, "Two things today: design review at ten and the team sync at half two.")
    await s.finish()
    return [t for t, _ in speakers.played]


async def test_a_slow_tool_round_is_acknowledged_from_one_render() -> None:
    bus, tts = EventBus(), FakeTTS()
    first, second = FakeSpeakers(), FakeSpeakers()
    spoken = await _turn(bus, tts, first, 0.15)
    assert spoken[0] == ACK and "design review" in " ".join(spoken[1:])
    assert (await _turn(bus, tts, second, 0.15))[0] == ACK
    assert tts.rendered.count(ACK) == 1  # the second time, the clip was already made


async def test_a_quick_tool_round_says_only_the_answer() -> None:
    spoken = await _turn(EventBus(), FakeTTS(), FakeSpeakers(), 0.0)
    assert ACK not in spoken


async def test_a_stop_before_the_acknowledgment_keeps_it_quiet() -> None:
    bus, tts, speakers = EventBus(), FakeTTS(), FakeSpeakers()
    s = SentenceSpeaker(bus, tts, speakers, "office", S).start()
    await bus.publish("brain.tool_call", {"session": S, "id": "1", "name": "calendar_events", "input": {}})
    await bus.publish("speaker.stop", {"room": "office"})  # barge-in
    await asyncio.sleep(0.15)
    await s.finish()
    assert speakers.played == []


async def test_another_rooms_tool_isnt_acknowledged_here() -> None:
    bus, tts, speakers = EventBus(), FakeTTS(), FakeSpeakers()
    s = SentenceSpeaker(bus, tts, speakers, "office", S).start()
    await bus.publish("brain.tool_call", {"session": "voice:kitchen", "id": "1", "name": "x", "input": {}})
    await asyncio.sleep(0.15)
    await _stream(bus, S, "Fine.")
    await s.finish()
    assert ACK not in [t for t, _ in speakers.played]
