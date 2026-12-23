"""Sentence-by-sentence speech while the reply is still streaming."""
from __future__ import annotations

from types import SimpleNamespace

from basil.events import EventBus
from basil.voice.streaming import SentenceSpeaker
from basil.voice.tts import Speech


class FakeTTS:
    name = "piper"

    def __init__(self) -> None:
        self.rendered: list[str] = []

    async def render(self, text: str) -> Speech:
        self.rendered.append(text)
        return Speech(text, text, b"RIFF" + text.encode(), "audio/wav")


class FakeSpeakers:
    supports_queue = True

    def __init__(self) -> None:
        self.played: list[tuple[str, bool]] = []

    async def speak(self, room, text, audio=None, mime="audio/wav", queue=False, client=None):
        self.played.append((text, queue))
        self.clients = getattr(self, "clients", []) + [client]
        return {"spoken": True}

    async def stop(self, room=None):
        return None


async def _stream(bus: EventBus, session: str, text: str, step: int = 7) -> None:
    for i in range(0, len(text), step):
        await bus.publish("brain.text", {"session": session, "delta": text[i:i + step]})


async def test_sentences_are_spoken_in_order_as_they_arrive():
    bus, tts, speakers = EventBus(), FakeTTS(), FakeSpeakers()
    s = SentenceSpeaker(bus, tts, speakers, "living_room", "voice:living_room").start()
    reply = ("Morning, Sam. Both doors are locked and the garage is closed, so the house is buttoned up. "
             "It's sixty-eight inside. Want the briefing?")
    await _stream(bus, "voice:living_room", reply)
    await bus.publish("brain.text", {"session": "voice:kitchen", "delta": "Other room. Ignore me."})
    await s.finish()
    spoken = [t for t, _ in speakers.played]
    # a short opening ("Morning, Sam.") takes the next words along, up to a clause, so the first clip plays long
    # enough to cover the next render: no "first sentence, long pause, the rest"
    assert spoken[0] == "Morning, Sam. Both doors are locked and the garage is closed,"
    assert " ".join(spoken) == reply and all(q for _, q in speakers.played)
    assert "Other room" not in " ".join(spoken)


async def test_later_clips_fit_what_is_already_queued():
    from basil.voice import streaming

    s = streaming.SentenceSpeaker(EventBus(), FakeTTS(), FakeSpeakers(), "living_room", "voice:living_room",
                                  clock=lambda: 100.0)
    s.chunks = ["already spoken"]  # past the first clip
    s.feed("Short one. A second sentence that is a fair bit longer than the first. And a third to finish it off. ")
    s._queued_until = 100.0 + 0.4  # almost nothing queued: one sentence at a time
    assert s.take() == "Short one."
    s._queued_until = 100.0 + 30.0  # plenty queued: everything that's complete goes in one clip
    assert s.take() == "A second sentence that is a fair bit longer than the first. And a third to finish it off."
    assert s.take() == ""


async def test_a_short_reply_is_still_spoken():
    bus, tts, speakers = EventBus(), FakeTTS(), FakeSpeakers()
    s = SentenceSpeaker(bus, tts, speakers, "living_room", "voice:living_room").start()
    await bus.publish("brain.tool_end", {"session": "voice:living_room", "name": "set_light", "ok": True})
    await _stream(bus, "voice:living_room", "Done.")  # backed by a tool that worked (brain/claims.py)
    await s.finish()
    assert [t for t, _ in speakers.played] == ["Done."]


def test_render_speed_is_learned():
    from basil.voice import streaming

    before = dict(streaming.SPEED)
    try:
        streaming.SPEED.update({"overhead": 0.6, "per_char": 0.035})
        for _ in range(12):
            streaming.learn(100, streaming.SPEED["overhead"] + 100 * 0.02)
        assert abs(streaming.SPEED["per_char"] - 0.02) < 0.003
        assert streaming.estimate(100) < 0.6 + 100 * 0.035
        streaming.learn(100, 0.001)  # an instant stand-in render teaches nothing
        assert abs(streaming.SPEED["per_char"] - 0.02) < 0.003
    finally:
        streaming.SPEED.update(before)


def test_the_opening_clip_follows_the_voice_speed():
    from basil.voice import streaming

    before = dict(streaming.SPEED)
    try:
        streaming.SPEED.update({"overhead": 0.5, "per_char": 0.022})  # the int8 model on the user's laptop
        fast = streaming.first_window()
        streaming.SPEED.update({"overhead": 0.6, "per_char": 0.035})  # the full-size model
        slow = streaming.first_window()
        assert 25 <= fast[0] < slow[0] <= 45 and fast[1] - fast[0] == streaming.FIRST_SPAN
        streaming.SPEED.update({"overhead": 5.0, "per_char": 0.5})  # a very slow machine: capped
        assert streaming.first_window()[0] == 60
    finally:
        streaming.SPEED.update(before)


def test_clip_length_comes_from_the_wav():
    import io
    import wave

    from basil.voice.streaming import clip_seconds

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x00" * 36000)
    assert clip_seconds(buf.getvalue(), "audio/wav", "x") == 1.5
    assert round(clip_seconds(b"not a wav", "audio/wav", "x" * 148), 1) == 10.0


async def test_a_long_first_sentence_starts_at_its_first_clause():
    bus, tts, speakers = EventBus(), FakeTTS(), FakeSpeakers()
    s = SentenceSpeaker(bus, tts, speakers, "living_room", "voice:living_room").start()
    reply = ("You've finished two of the twenty-eight steps on the plan, and next up is the Jefferson clearance "
             "letter. Call them in the morning.")
    await _stream(bus, "voice:living_room", reply)
    await s.finish()
    spoken = [t for t, _ in speakers.played]
    assert spoken[0] == "You've finished two of the twenty-eight steps on the plan,"  # no wait for the full stop
    assert " ".join(spoken) == reply  # nothing lost or doubled


async def test_barge_in_drops_the_rest():
    bus, tts, speakers = EventBus(), FakeTTS(), FakeSpeakers()
    s = SentenceSpeaker(bus, tts, speakers, "living_room", "voice:living_room").start()
    await _stream(bus, "voice:living_room", "First sentence here. ")
    await bus.publish("speaker.stop", {"room": None})
    await _stream(bus, "voice:living_room", "This should never be said aloud because you interrupted me.")
    await s.finish()
    assert all("never" not in t for t, _ in speakers.played)


async def test_pipeline_streams_voice_replies(monkeypatch):
    from basil.voice.pipeline import VoicePipeline
    from basil.voice.wakeword import WakeWordMatcher

    from basil.voice import streaming

    # the opening cut follows the learned render speed, which earlier tests move: pin it
    monkeypatch.setitem(streaming.SPEED, "overhead", 0.6)
    monkeypatch.setitem(streaming.SPEED, "per_char", 0.035)
    bus, tts, speakers = EventBus(), FakeTTS(), FakeSpeakers()
    said: list[dict] = []
    bus.subscribe("voice.say", lambda e: said.append(e.data))

    class Brain:
        available = True

        async def ask(self, text, session, source, room):
            await bus.publish("brain.turn_start", {"session": session, "text": text})
            await bus.publish("brain.tool_end", {"session": session, "name": "set_light", "ok": True,
                                                 "result": {"room": "kitchen", "on": True}})
            await _stream(bus, session, "The kitchen light is on now. Anything else?")
            return SimpleNamespace(text="The kitchen light is on now. Anything else?")

    from basil.voice.pipeline import CURRENT_CLIENT

    pipe = VoicePipeline(bus, Brain(), SimpleNamespace(), tts, speakers, None, None, WakeWordMatcher())
    token = CURRENT_CLIENT.set("phone123")
    try:
        result = await pipe.handle_text("turn on the kitchen light")
    finally:
        CURRENT_CLIENT.reset(token)
    assert speakers.clients == ["phone123"]  # only the asking HUD plays the reply
    assert result.handled_by == "brain"
    # a two-line reply is one clip: two short clips would each pay the fixed render cost and leave a gap
    # "Anything else?" after the answer is a question nobody needed (basil/voice/othervoice.py): it isn't spoken
    assert [t for t, _ in speakers.played] == ["The kitchen light is on now."]
    assert said and said[-1]["has_audio"] and said[-1]["streamed"] == 1
    assert said[-1]["left_s"] >= 0  # seconds of speech still to play: the screens stay up that long
