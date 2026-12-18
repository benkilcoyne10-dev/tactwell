"""How fast Basil talks: 1.2× by default, changed by voice, applied to every voice engine."""
from __future__ import annotations

import asyncio
from typing import Any

from basil.voice import speed
from basil.voice.tts import SpeechEngine


class Engine:
    name = "kokoro"

    def __init__(self) -> None:
        self.speed = 1.0
        self.used: list[float] = []

    async def synthesize(self, text: str) -> tuple[bytes, str]:
        self.used.append(self.speed)
        return b"RIFF", "audio/wav"


def test_default_and_voice_commands(db) -> None:  # type: ignore[no-untyped-def]
    tts = SpeechEngine(Engine())
    assert speed.get(db) == 1.2  # faster than the voice's own pace unless the user says otherwise
    assert speed.answer(db, tts, "Basil, talk faster") == "Faster: 1.3×." and tts.speed == 1.3
    assert speed.answer(db, tts, "slow down") == "Slower: 1.2×."
    assert speed.answer(db, tts, "normal speed") == "Back to 1×, my natural pace."
    for _ in range(10):
        speed.answer(db, tts, "talk faster")
    assert speed.get(db) == 1.6 and speed.answer(db, tts, "talk faster") == "That's as fast as I go."
    assert speed.answer(db, tts, "what's the speed limit") is None


def test_every_render_uses_the_setting() -> None:
    engine = Engine()
    tts = SpeechEngine(engine)
    tts.speed = 1.25
    asyncio.run(tts.render("Hello there."))
    assert engine.used == [1.25]


def test_the_cap_is_the_active_voices_own(db) -> None:  # type: ignore[no-untyped-def]
    from basil.voice.tts import ElevenLabsTTS

    tts = SpeechEngine(ElevenLabsTTS("key", "voice"))
    db.set_setting(speed.KEY, "1.5")  # set while the local voice was talking
    assert speed.answer(db, tts, "talk faster") == "That's as fast as I go."
    assert speed.answer(db, tts, "slow down") == "Slower: 1.1×."  # audible at once
    assert speed.set_speed(db, tts, 1.5) == 1.2 and tts.speed == 1.2
