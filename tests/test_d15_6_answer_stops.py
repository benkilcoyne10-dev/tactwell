"""D15-6: a voice answer still being worked out when Basil stops is cancelled, and its streamer lets go of the bus."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from basil.app import BasilApp
from basil.events import EventBus
from basil.voice import pipeline as vp
from basil.voice.tts import Speech, SpeechEngine
from tests.conftest import FakeAnthropic


class NeverBrain:
    """Still thinking: the answer never comes."""
    available = True

    def __init__(self) -> None:
        self.started = asyncio.Event()

    async def ask(self, text, session, source, room, **kw):  # type: ignore[no-untyped-def]
        self.started.set()
        await asyncio.Event().wait()

    def current_turn(self, session: str) -> int:
        return 0


class ClipTTS:
    name = "piper"

    async def render(self, text: str) -> Speech:
        return Speech(text, text, b"RIFF" + text.encode(), "audio/wav")


class QueueSpeakers:
    supports_queue = True
    local_playback = False

    async def speak(self, room, text, audio=None, mime="audio/wav", queue=False, client=None, volume=1.0):  # type: ignore[no-untyped-def]
        return {"spoken": True}

    async def stop(self, room=None):  # type: ignore[no-untyped-def]
        return None


def _running(pipe) -> list[asyncio.Task]:  # type: ignore[no-untyped-def]
    return [t for t in pipe.__dict__.get("_answering", set()) if not t.done()]


async def test_close_cancels_the_answer_and_frees_the_bus() -> None:
    bus, brain = EventBus(), NeverBrain()
    pipe = vp.VoicePipeline(bus, brain, None, SpeechEngine(ClipTTS()), QueueSpeakers())
    before = len(bus._subs)
    token = vp.DETACH_ANSWER.set(True)
    try:
        await pipe.handle_text("hey basil why is the sky blue", "office", require_wake=True)
    finally:
        vp.DETACH_ANSWER.reset(token)
    await asyncio.wait_for(brain.started.wait(), 2)
    assert _running(pipe) and len(bus._subs) > before  # the streamer is listening for the reply
    await asyncio.wait_for(pipe.close(), 2)
    assert not _running(pipe)
    assert len(bus._subs) == before  # brain.text, speaker.stop and the rest let go
    workers = [t for t in asyncio.all_tasks() if t.get_name().startswith("sentence-speaker")]
    assert all(t.done() for t in workers)


async def test_app_stop_leaves_no_voice_answer_running(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    brain = NeverBrain()
    basil.voice.brain = brain
    token = vp.DETACH_ANSWER.set(True)
    try:
        await basil.voice.handle_text("hey basil why is the sky blue", "office", require_wake=True)
    finally:
        vp.DETACH_ANSWER.reset(token)
    await asyncio.wait_for(brain.started.wait(), 2)
    left = _running(basil.voice)
    assert left
    await basil.stop()
    assert all(t.done() for t in left), "a voice answer kept running after Basil stopped"
