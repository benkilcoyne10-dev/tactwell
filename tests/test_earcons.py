"""Earcons (Dec 8, JARVIS research round 1, "Brief Mode"): a light or plug switched by voice gets a short "done"
tone on the speaker that heard it instead of a spoken confirmation. The words still go to the HUD. Anything with
news in it (a time, a failure, a question, the simulator's note) is still spoken. BASIL_EARCONS=0 turns it off."""
from __future__ import annotations

import io
import wave

import pytest

from basil.voice import earcons
from tests.conftest import FakeAnthropic, text_message


@pytest.mark.parametrize("reply", [
    "Lights on: living room.", "Lights off: kitchen, office.", "Lights at 40%: bedroom.", "Lights off: all 6 rooms.",
    "Desk fan on.", "Coffee maker off.",
])
def test_switch_confirmations_get_the_tone(reply: str) -> None:
    assert earcons.is_toggle_reply(reply)


@pytest.mark.parametrize("reply", [
    "Alarm set for 3:30 PM. Say undo to take it back.", "Thermostat set to 70.", "I don't know a room called attic.",
    "There's no light set up for garage.", "Lights on: living room. (That's the simulator; Home Assistant isn't "
    "connected yet.)", "Is the kitchen light on?", "It's 3:30 PM.", "Front door is open.", "",
    "The house isn't connected yet, so there are no lights to switch.",
])
def test_anything_with_news_is_still_spoken(reply: str) -> None:
    assert not earcons.is_toggle_reply(reply)


def test_the_tone_is_short_and_a_real_wav() -> None:
    with wave.open(io.BytesIO(earcons.done_tone())) as w:
        seconds = w.getnframes() / w.getframerate()
        assert w.getnchannels() == 1 and w.getsampwidth() == 2
    assert 0.12 <= seconds <= 0.3


def test_on_unless_turned_off(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_EARCONS", raising=False)
    assert earcons.enabled()
    monkeypatch.setenv("BASIL_EARCONS", "0")
    assert not earcons.enabled()


async def _app(settings, clock):  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    app = BasilApp(settings, FakeAnthropic(script=[text_message("Okay.")] * 10), clock=clock, background=False,
                   mcp_config={})
    await app.start()
    app.instant._tail = lambda: ""  # a real house: no simulator note on the end
    rendered: list[str] = []
    real = app.voice.tts.render

    async def render(text):  # type: ignore[no-untyped-def]
        rendered.append(text)
        return await real(text)

    app.voice.tts.render = render  # type: ignore[method-assign]
    return app, rendered


async def test_a_voice_light_switch_plays_the_tone_not_a_voice(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_EARCONS", raising=False)
    app, rendered = await _app(settings, clock)
    try:
        result = await app.voice.handle_text("hey basil turn on the living room lights", room="living_room")
        assert result.reply == "Lights on: living room."  # the words, for the HUD
        assert rendered == []  # nothing was voiced
        assert result.handled_by == "command" and result.spoken.get("earcon") is True
        played = app.hardware.speakers.history[-1]
        assert played["has_audio"] and played["text"] == "Lights on: living room."
        later = await app.voice.handle_text("hey basil what time is it", room="living_room")
        assert later.reply.startswith("It's ") and rendered  # an answer is still said
    finally:
        await app.stop()


async def test_turned_off_it_speaks_as_before(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("BASIL_EARCONS", "0")
    app, rendered = await _app(settings, clock)
    try:
        await app.voice.handle_text("hey basil turn on the living room lights", room="living_room")
        assert rendered == ["Lights on: living room."]
    finally:
        await app.stop()
