"""SR19: words that weren't for Basil never reach basil.log, only how many there were."""
from __future__ import annotations

import logging

from basil.app import BasilApp
from tests.conftest import FakeAnthropic


class Ears:
    name = "parakeet"

    async def transcribe(self, audio: bytes) -> str:
        return "my card number is on the fridge"


async def test_overheard_words_are_not_logged(settings, clock, caplog) -> None:  # type: ignore[no-untyped-def]
    app = BasilApp(settings, FakeAnthropic(script=[]), clock=clock, background=False, mcp_config={}, stt=Ears())
    await app.start()
    try:
        with caplog.at_level(logging.DEBUG, logger="basil"):
            for _ in range(2):  # the second is dropped as a second copy
                result = await app.voice.handle_audio(b"RIFF-clip", room="living_room", require_wake=True)
                assert result.handled_by == "ignored"
        assert "fridge" not in caplog.text
        assert "no wake word in those 31 chars" in caplog.text
    finally:
        await app.stop()
