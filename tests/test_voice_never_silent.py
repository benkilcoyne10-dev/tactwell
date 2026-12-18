"""Voice never fails silently: every way a voice turn can fail ends in one short spoken line or something on the HUD.
One test per path. Nothing here plays a sound: the speakers, the mic and the voices are all fakes."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from basil.brain import claims
from basil.hal import simulator
from basil.hal.simulator import SimulatedSpeakers
from basil.skills.registry import Tool, ToolRegistry, obj_schema
from basil.voice.audio import pcm_to_wav
from basil.voice.local_mic import LocalMicListener
from basil.voice.pipeline import DETACH_ANSWER, VoicePipeline
from basil.voice.streaming import SentenceSpeaker
from basil.voice.tts import Speech, SpeechEngine
from tests.conftest import Recorder
from tests.test_pc_mic_recovery import DevicesSD, FakeSD, Quiet, fast, until
from tests.test_streaming_speech import FakeSpeakers
from tests.test_voice import FakeBrain, FakeSTT, make

WAV = pcm_to_wav(np.zeros(1600))
HUD = Path(__file__).resolve().parent.parent / "hud" / "src"


class Cloud:
    """ElevenLabs when the account, the internet or the month's characters are gone."""

    name, cloud = "elevenlabs", True

    def __init__(self, error: BaseException) -> None:
        self.error = error

    async def synthesize(self, text: str) -> tuple[bytes, str]:
        raise self.error


class Kokoro:
    name = "kokoro"

    def __init__(self, fail: bool = False) -> None:
        self.fail, self.said = fail, []  # type: ignore[var-annotated]

    async def synthesize(self, text: str) -> tuple[bytes, str]:
        if self.fail:
            raise RuntimeError("kokoro model missing")
        self.said.append(text)
        return WAV, "audio/wav"


class NoDevice(FakeSD):
    """PortAudio with no input device (its PortAudioError isn't a RuntimeError: that one means "not installed")."""

    def InputStream(self, **kw: Any) -> Any:  # noqa: N802 - sounddevice's name
        if self.fail_next:
            self.fail_next -= 1
            raise OSError("Error querying device -1")
        return super().InputStream(**kw)


def voiced(bus: Any, brain: Any, tts: Any, speakers: Any = None) -> tuple[VoicePipeline, Any]:
    speakers = speakers or SimulatedSpeakers(bus)
    return VoicePipeline(bus, brain, FakeSTT(""), tts, speakers), speakers


def listener(pipeline: Any, sd: Any = None) -> tuple[LocalMicListener, list[str]]:
    mic, notes = LocalMicListener(pipeline, sd_module=sd or FakeSD()), []  # type: ignore[var-annotated]
    mic.notice = notes.append
    return mic, notes


# ------------------------------------------------------------------ 1. no mic, or the EMEET gone
@pytest.mark.asyncio
async def test_a_mic_that_doesnt_open_is_shown_and_so_is_its_return(monkeypatch: pytest.MonkeyPatch) -> None:
    sd = NoDevice()
    sd.fail_next = 1
    fast(monkeypatch, [True])
    mic, notes = listener(Quiet(), sd)
    mic.start()
    try:
        assert notes == ["The desk mic didn't open, so I can't hear \"hey basil\" at the desk yet. I'll keep trying."]
        await until(lambda: len(sd.streams) == 1)  # the watchdog opened it
        sd.streams[0].send()
        await until(lambda: len(notes) == 2)
        assert notes[1] == "The desk mic is working again: I can hear you."  # and nothing in between
    finally:
        await mic.stop()


@pytest.mark.asyncio
async def test_off_the_screen_nobody_is_at_the_desk_so_nothing_is_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    sd = NoDevice()
    sd.fail_next = 1
    fast(monkeypatch, [False])  # Remote Desktop, or the nightly restart: no sound devices is expected
    mic, notes = listener(Quiet(), sd)
    mic.start()
    try:
        await asyncio.sleep(0.15)
        assert notes == []
    finally:
        await mic.stop()


@pytest.mark.asyncio
async def test_a_mic_that_dies_and_wont_reopen_is_shown_once(monkeypatch: pytest.MonkeyPatch) -> None:
    sd = NoDevice()
    fast(monkeypatch, [True])
    mic, notes = listener(Quiet(), sd)
    mic.start()
    try:
        sd.streams[0].send()
        sd.fail_next = 3  # three reopens fail before the EMEET is back
        await until(lambda: len(sd.streams) == 2, timeout=2.0)
        assert notes == ["The desk mic stopped working, so I can't hear \"hey basil\" at the desk. I'm trying to "
                         "reopen it."]
        sd.streams[1].send()
        await until(lambda: len(notes) == 2)
        assert notes[1] == "The desk mic is working again: I can hear you."
    finally:
        await mic.stop()


@pytest.mark.asyncio
async def test_the_emeet_unplugged_is_shown_with_the_mic_used_instead(monkeypatch: pytest.MonkeyPatch) -> None:
    sd = DevicesSD(desk_mic=False)
    fast(monkeypatch, [True])
    monkeypatch.setattr(LocalMicListener, "PREFERRED_EVERY_S", 0.05)
    mic, notes = listener(Quiet(), sd)
    mic.preferred = "Luna"
    mic.start()
    try:
        for _ in range(10):  # the laptop's own mic keeps sending: no stall, just the wrong mic
            sd.streams[-1].send()
            await asyncio.sleep(0.02)
        assert notes == ["The Luna mic isn't connected. I'm listening on Microphone Array (Intel Smart Sound) until "
                         "it's back."]
        sd.plugged = True
        for _ in range(30):
            sd.streams[-1].send()
            await asyncio.sleep(0.02)
            if mic._on_preferred():
                break
        assert notes[1:] == ["The Luna mic is back: I'm listening on it again."]
    finally:
        await mic.stop()


async def test_no_sound_library_turns_the_mic_off_and_the_hud_says_so(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import sys

    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    settings.local_mic = True
    monkeypatch.setitem(sys.modules, "sounddevice", None)  # not installed: no real mic is ever opened here
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=True, mcp_config={})
    await basil.start()
    try:
        await asyncio.sleep(0.05)
        assert basil.mic is None
        rows = basil.db.query("SELECT text, spoken FROM notifications WHERE kind='mic'")
        assert [(r["text"], r["spoken"]) for r in rows] == [
            ("The desk mic is off: the sound library it needs isn't installed on this PC.", 0)]
    finally:
        await basil.stop()


# ------------------------------------------------------------------ 2. an empty transcript
async def test_pressing_talk_and_being_heard_as_nothing_is_said_on_the_hud(bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus)
    pipe, _, _ = make(bus, stt=FakeSTT("  "))
    result = await pipe.handle_audio(WAV, room="kitchen")
    # room noise must never make Basil talk, so the pipeline stays quiet and the screen that asked says it
    assert result.handled_by == "ignored" and not result.heard and rec.of("voice.say") == []
    console = (HUD / "components" / "Console.tsx").read_text(encoding="utf-8")
    assert 'else if (!result.heard) setMicError("I didn\'t catch that. Try again a little closer to the phone.");' \
        in console
    assert '!r.heard && !wake ? "I didn\'t catch that. Try again a little closer to the phone."' in console


async def test_a_sure_hey_basil_that_came_back_empty_gets_a_yes(bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus, "voice.say")
    pipe, _, _ = make(bus)
    mic, _ = listener(pipe)
    mic._after_lost_wake({"heard": "", "reply": "", "handled_by": "ignored"}, sure=True)
    assert mic._awaiting  # the question may still be coming
    mic._awaiting = time.monotonic() - mic.PARK_S - 0.1  # it didn't
    await mic.feed(np.zeros(1600, dtype=np.float32))
    assert [e.data["text"] for e in rec.events] == ["Yes?"]


# ------------------------------------------------------------------ 3. the wake word with no command after it
async def test_hey_basil_alone_is_answered(bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus, "voice.say")
    pipe, _, _ = make(bus)
    wake = await pipe.handle_text("Hey Basil.", room="kitchen", require_wake=True)
    assert wake.reply == "Yes?" and rec.events[0].data["text"] == "Yes?"
    # the PC mic holds the "Yes?" a moment for the question; when none comes it's said then
    pipe2, _, _ = make(bus)
    held = await pipe2.handle_text("Hey Basil.", room="office", require_wake=True, hold_wake=True)
    assert held.handled_by == "wake_only" and len(rec.events) == 1
    await pipe2.acknowledge("office")
    assert [e.data["text"] for e in rec.events] == ["Yes?", "Yes?"]


# ------------------------------------------------------------------ the speech-to-text failing
async def test_a_clip_that_cant_be_transcribed_is_said_at_the_desk_and_shown_on_the_hud(bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus)
    pipe, _, _ = make(bus, stt=FakeSTT(RuntimeError("model crashed")))
    result = await pipe.handle_audio(WAV, room="living_room", require_wake=True)
    assert result.handled_by == "error" and result.reply == "I couldn't make that out."  # the HUD that asked shows it
    assert rec.of("voice.error")[0]["error"] == "RuntimeError: model crashed"  # ...and the service map goes red
    assert 'if (result.handled_by === "error") setMicError(result.reply' in (
        HUD / "components" / "Console.tsx").read_text(encoding="utf-8")
    mic, _ = listener(pipe)
    await mic._say_unheard(result.to_dict(), sure=False)  # a guessed wake: no words out loud for room noise
    assert rec.of("voice.say") == []
    pipe.song_playing = lambda: True  # type: ignore[method-assign]
    await mic._say_unheard(result.to_dict(), sure=True)  # over a song the wake itself is a guess
    assert rec.of("voice.say") == []
    pipe.song_playing = lambda: False  # type: ignore[method-assign]
    await mic._say_unheard(result.to_dict(), sure=True)
    assert [s["text"] for s in rec.of("voice.say")] == ["I couldn't make that out."]
    await mic._say_unheard({"heard": "", "reply": "", "handled_by": "ignored"}, sure=True)  # only for a failure
    assert len(rec.of("voice.say")) == 1


# ------------------------------------------------------------------ 4. the model times out or errors
class Failing(FakeBrain):
    def __init__(self, error: BaseException) -> None:
        super().__init__()
        self.error = error

    async def ask(self, text: str, session: str, source: str, room: str) -> Any:
        raise self.error


@pytest.mark.parametrize("error", [TimeoutError(), RuntimeError("overloaded")], ids=["timeout", "error"])
async def test_a_model_that_times_out_or_errors_is_said_out_loud(bus, error: BaseException) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus)
    pipe, _, _ = make(bus, Failing(error))
    result = await pipe.handle_text("what's on today", room="kitchen")
    assert result.handled_by == "error" and result.reply == "I hit a snag with that. Check the console for details."
    assert [s["text"] for s in rec.of("voice.say")] == [result.reply]
    assert rec.of("voice.error")[0]["error"].startswith(type(error).__name__)


async def test_the_desk_mic_hears_the_snag_too_though_nobody_waits_on_its_answer(bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus, "voice.say")
    pipe, _, _ = make(bus, Failing(TimeoutError()))
    token = DETACH_ANSWER.set(True)  # the PC mic: Basil answers on the side while the mic goes on listening
    try:
        result = await pipe.handle_text("what's on today", room="kitchen")
    finally:
        DETACH_ANSWER.reset(token)
    assert result.spoken == {"detached": True}
    await asyncio.gather(*pipe._answering)
    assert [e.data["text"] for e in rec.events] == ["I hit a snag with that. Check the console for details."]


async def test_an_answer_on_the_side_that_crashes_anywhere_else_still_ends_in_words(bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus)
    pipe, speakers, _ = make(bus)

    async def crash(*args: Any) -> Any:
        raise KeyError("no such room")

    pipe._answered = crash  # type: ignore[method-assign]
    await pipe._answer_on_the_side(None, "hello", "hello", "kitchen", speakers, True)
    assert [s["text"] for s in rec.of("voice.say")] == ["I hit a snag with that."]
    assert rec.of("voice.error")[0] == {"room": "kitchen", "error": "KeyError: 'no such room'"}
    await pipe._answer_on_the_side(None, "hello", "hello", "kitchen", speakers, False)  # the phone plays its own
    assert len(rec.of("voice.say")) == 1 and len(rec.of("voice.error")) == 2


@pytest.mark.asyncio
async def test_a_turn_from_the_mic_that_crashes_is_shown_once_not_per_chunk() -> None:
    mic, notes = listener(Quiet())

    async def crash(chunk: Any) -> Any:
        raise ValueError("bad chunk")

    mic.feed = crash  # type: ignore[method-assign]
    mic.start()
    try:
        for _ in range(5):
            mic._queue.put_nowait(np.zeros(1600, dtype=np.float32))
        await asyncio.sleep(0.05)
        assert notes == ["Something went wrong with what the desk mic just heard, so I didn't answer it."]
    finally:
        await mic.stop()


# ------------------------------------------------------------------ 5. a tool fails
async def test_a_tool_that_raises_or_hangs_goes_back_to_the_model_as_an_error() -> None:
    async def boom(args: Any, ctx: Any) -> Any:
        raise RuntimeError("bulb offline")

    async def hang(args: Any, ctx: Any) -> Any:
        await asyncio.sleep(5)

    registry = ToolRegistry()
    registry.register(Tool("set_light", "x", obj_schema(), boom))
    registry.register(Tool("slow", "x", obj_schema(), hang, timeout_s=0.01))
    failed = await registry.execute("set_light", {})
    assert failed.is_error and failed.content == "RuntimeError: bulb offline"  # the turn goes on: the model answers
    slow = await registry.execute("slow", {})
    assert slow.is_error and "timed out" in slow.content


@pytest.mark.parametrize("text,said", [("", claims.EMPTY_REPLY), ("I turned off the lights.", claims.UNBACKED_REPLY),
                                       ("The bulb isn't answering.", "The bulb isn't answering.")],
                         ids=["no words", "a claim", "the model's own words"])
async def test_after_a_failed_tool_basil_says_so_and_never_done(bus, text: str, said: str) -> None:  # type: ignore[no-untyped-def]
    class Brain(FakeBrain):
        async def ask(self, text_: str, session: str, source: str, room: str) -> Any:
            return SimpleNamespace(text=text, tool_calls=[{"name": "set_light", "ok": False}])

    rec = Recorder(bus, "voice.say")
    pipe, _, _ = make(bus, Brain())
    result = await pipe.handle_text("turn off the lights", room="kitchen")
    assert result.reply == said and [e.data["text"] for e in rec.events] == [said]


# ------------------------------------------------------------------ 6. ElevenLabs fails
@pytest.mark.parametrize("error", [RuntimeError("ElevenLabs error 401: quota"), TimeoutError()],
                         ids=["refused", "timeout"])
async def test_elevenlabs_failing_means_kokoro_says_it_and_nothing_is_said_about_that(bus, error) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus)
    kokoro = Kokoro()
    pipe, speakers = voiced(bus, FakeBrain("It's four o'clock."), SpeechEngine(Cloud(error), kokoro))
    result = await pipe.handle_text("what time is it", room="kitchen")
    assert result.reply == "It's four o'clock." and kokoro.said == ["It's four o'clock."]
    said = rec.of("voice.say")
    assert len(said) == 1 and said[0]["text"] == "It's four o'clock." and said[0]["has_audio"] is True
    assert rec.of("speaker.play")[0]["audio_b64"]  # Kokoro's clip is what plays
    assert rec.of("voice.error") == []  # not a failed turn, and not a word about the voice
    assert not any(w in said[0]["text"].lower() for w in ("eleven", "kokoro", "voice", "fallback"))


async def test_both_voices_failing_leaves_the_words_for_the_screens_own_voice(bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus, "voice.say")
    engine = SpeechEngine(Cloud(RuntimeError("no internet")), Kokoro(fail=True))
    speech = await engine.render("It's four o'clock.")  # before: this raised, and the turn ended in silence
    assert speech.audio is None and speech.text == "It's four o'clock." and "kokoro model missing" in engine.last_error
    pipe, _ = voiced(bus, FakeBrain("It's four o'clock."), engine)
    await pipe.handle_text("what time is it", room="kitchen")
    assert [(e.data["text"], e.data["has_audio"]) for e in rec.events] == [("It's four o'clock.", False)]
    # a reply with no clip is read by the HUD's own browser voice
    assert 'if (ev.topic === "voice.say" && !d.has_audio) say(' in (HUD / "useBasil.ts").read_text(encoding="utf-8")


class Flaky:
    """A voice that loses the clip for one sentence in the middle of a streamed answer."""

    name = "kokoro"

    def __init__(self, lose: int) -> None:
        self.lose, self.calls = lose, 0

    async def render(self, text: str) -> Speech:
        self.calls += 1
        if self.calls == self.lose:
            raise RuntimeError("render failed")
        return Speech(text, text, WAV, "audio/wav")


REPLY = ("The first sentence is long enough to stand alone as its own clip. The second sentence follows right "
         "behind it. And the third one ends the answer.")


class Streaming(FakeBrain):
    def __init__(self, bus: Any) -> None:
        super().__init__(REPLY)
        self.bus = bus

    async def ask(self, text: str, session: str, source: str, room: str) -> Any:
        await self.bus.publish("brain.turn_start", {"session": session, "text": text})
        for i in range(0, len(REPLY), 9):
            await self.bus.publish("brain.text", {"session": session, "delta": REPLY[i:i + 9]})
        return SimpleNamespace(text=REPLY)


async def test_a_sentence_whose_clip_fails_mid_answer_is_still_said(bus) -> None:  # type: ignore[no-untyped-def]
    speakers = FakeSpeakers()
    pipe, _ = voiced(bus, Streaming(bus), Flaky(lose=2), speakers)
    result = await pipe.handle_text("tell me", room="kitchen")
    assert result.reply == REPLY and result.spoken["streamed"] >= 1
    spoken = " ".join(t for t, _ in speakers.played)
    assert sorted(spoken.split()) == sorted(REPLY.split())  # every word reached the speaker, none of them twice


async def test_the_streamer_keeps_what_it_couldnt_say(bus) -> None:  # type: ignore[no-untyped-def]
    class NoClip:
        name = "kokoro"

        async def render(self, text: str) -> Speech:
            return Speech(text, text, None, "text/plain")

    s = SentenceSpeaker(bus, NoClip(), FakeSpeakers(), "kitchen", "voice:kitchen")
    await s._speak("One sentence.")
    assert s.missed == ["One sentence."] and s.played == 0
    s.cancelled = True  # the user said stop: what's left is dropped, not kept for later
    await s._speak("Another one.")
    assert s.missed == ["One sentence."]


# ------------------------------------------------------------------ 7. the speaker gone
async def test_a_speaker_that_wont_take_the_clip_leaves_the_reply_to_the_hud(bus) -> None:  # type: ignore[no-untyped-def]
    class Gone(SimulatedSpeakers):
        async def speak(self, *args: Any, **kw: Any) -> dict[str, Any]:
            raise OSError("no output device")

    rec = Recorder(bus, "voice.say")
    pipe, _ = voiced(bus, FakeBrain("Both doors are locked."), SpeechEngine(Kokoro()), Gone(bus))
    result = await pipe.handle_text("are the doors locked", room="kitchen")
    assert result.reply == "Both doors are locked."
    said = rec.events[0].data
    assert said["text"] == "Both doors are locked." and said["spoken"] is False and said["error"] == "no output device"
    assert said["has_audio"] is False  # so the screen's own voice reads it, and the service map doesn't call it fine


def test_the_desk_speaker_failing_to_play_is_shown_once(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    def unplugged() -> Any:
        raise OSError("PortAudio: device unavailable")

    notes: list[str] = []
    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(query_devices=unplugged))
    monkeypatch.setattr(simulator, "DESK_NOTE", notes.append)
    monkeypatch.setattr(simulator, "_desk_route", {"name": None})
    for _ in range(3):  # three sentences of one answer
        simulator.play_on_device(simulator.wake_chime(), "Speakers (EMEET", True)
    assert notes == ["The desk speaker didn't play my answer. It's in the chat on the screen."]
