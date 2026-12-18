"""Overheard words are not judged by a paid call once today's cap is used up."""
from __future__ import annotations

from basil.app import BasilApp

from tests.conftest import FakeAnthropic


async def test_room_speech_costs_nothing_past_the_daily_cap(settings, clock, monkeypatch):
    class Heard:
        async def transcribe(self, audio: bytes) -> str:
            return audio.decode()

    claude = FakeAnthropic()
    basil = BasilApp(settings, claude, clock=clock, background=False, mcp_config={})
    await basil.start()
    basil.voice.stt = Heard()
    monkeypatch.setattr(basil.brain, "over_budget", lambda: True)
    for words, kw in ((b"did you feed the dog yet", {"implicit": True}),
                      (b"hey baby come on over", {"wake_check": True})):
        assert (await basil.voice.handle_audio(words, **kw)).handled_by == "ignored", words
    assert not claude.stream_calls and not claude.create_calls
    await basil.stop()
