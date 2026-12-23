"""Voice: audio helpers, the Basil wake word, the BAH-zil respelling, TTS backends, STT and the loop."""
from __future__ import annotations

import asyncio
import io
import wave
from datetime import date
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from basil.hal.simulator import SimulatedSpeakers
from basil.security import ConfirmationManager, hash_pin
from basil.voice.audio import EnergyVAD, is_wav, pcm_to_wav, resample, rms, wav_to_pcm
from basil.voice.local_mic import LocalMicListener
from basil.voice.pipeline import VoicePipeline, extract_pin
from basil.voice.stt import NullSTT, STTUnavailable, WhisperSTT, build_stt
from basil.voice.tts import (BrowserTTS, ElevenLabsTTS, PiperTTS, SpeechEngine, apply_pronunciations, build_tts,
                             clean_for_speech)
from basil.voice.wakeword import WakeWordMatcher
from tests.conftest import Recorder


# ------------------------------------------------------------------ audio
def test_wav_round_trip_and_helpers() -> None:
    tone = (0.5 * np.sin(np.linspace(0, 2 * np.pi * 440, 16000))).astype(np.float32)
    wav = pcm_to_wav(tone)
    assert is_wav(wav) and not is_wav(b"nope")
    back, rate = wav_to_pcm(wav)
    assert rate == 16000 and np.allclose(back, tone, atol=1e-3)
    assert pcm_to_wav(np.array([1, -1], dtype=np.int16))[:4] == b"RIFF"
    assert abs(rms(tone) - 0.5 / np.sqrt(2)) < 0.01 and rms(np.array([])) == 0.0
    assert len(resample(tone, 16000, 8000)) == 8000
    assert resample(tone, 16000) is not None and len(resample(np.array([]), 8000)) == 0


def test_wav_to_pcm_stereo_and_8bit() -> None:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(1)
        wav.setframerate(8000)
        wav.writeframes(bytes([128, 255] * 100))
    samples, rate = wav_to_pcm(buffer.getvalue())
    assert rate == 8000 and samples.shape == (100,) and samples.mean() > 0.4
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(3)
        wav.setframerate(8000)
        wav.writeframes(b"\x00" * 30)
    with pytest.raises(ValueError):
        wav_to_pcm(buffer.getvalue())


def test_energy_vad_segments_speech() -> None:
    vad = EnergyVAD(silence_ms=300, min_speech_ms=200)
    silence = np.zeros(16000 // 2, dtype=np.float32)
    speech = (0.2 * np.sin(np.linspace(0, 400, 16000))).astype(np.float32)
    assert vad.feed(silence) == []
    assert vad.feed(speech) == [] and vad.speaking
    done = vad.feed(silence)
    assert len(done) == 1 and len(done[0]) > 16000 * 0.9 and not vad.speaking
    blip = (0.2 * np.ones(480)).astype(np.float32)
    assert vad.feed(np.concatenate([blip, silence])) == []  # too short to count
    long_vad = EnergyVAD(max_speech_s=1.0)
    assert len(long_vad.feed(np.concatenate([speech, speech]))) == 1


# ------------------------------------------------------------------ wake word
@pytest.mark.parametrize("said,rest", [
    ("Basil, turn on the kitchen lights", "turn on the kitchen lights"),
    ("Hey Bazil what's the weather", "what's the weather"),
    ("okay bahzil lock up", "lock up"),
    ("Bazel. Start gym mode.", "Start gym mode."),
    ("hey bah zil timer for ten minutes", "timer for ten minutes"),
    ("Basle, are you there", "are you there"),
    ("basil", ""),
])
def test_wake_word_variants(said: str, rest: str) -> None:
    assert WakeWordMatcher().match(said) == (True, rest)


@pytest.mark.parametrize("said", ["add basil to the shopping list", "I like basel switzerland a lot", "hello there",
                                  "bas", ""])
def test_wake_word_negatives(said: str) -> None:
    heard, _ = WakeWordMatcher().match(said)
    assert heard is False


# ------------------------------------------------------------------ TTS
def test_pronunciation_and_cleaning() -> None:
    assert apply_pronunciations("I'm Basil. BASIL! basil, not basilica.") == "I'm Bahzil. BAHZIL! bahzil, not basilica."
    assert apply_pronunciations("Hi the user", {"the user": "Benn"}) == "Hi Benn"
    cleaned = clean_for_speech("**Done.** See [the plan](https://x.y) at https://a.b\n- one\n```code```\n`x`")
    assert cleaned == "Done. See the plan at one x"


def test_iso_dates_are_said_as_words() -> None:
    today = date(2026, 12, 16)
    assert clean_for_speech("Due 2026-12-21.", today) == "Due December 21st."
    assert clean_for_speech("**2027-01-05**, then 2027-03-02 and 2027-05-13", today) == (
        "January 5th, 2027, then March 2nd, 2027 and May 13th, 2027")
    # not dates: a file name, a timestamp, a longer number, a month that doesn't exist
    for left in ("2026-12-15.wav", "2026-12-15T09:30", "12026-12-150", "log-2026-12-15", "2026-13-40"):
        assert clean_for_speech(left, today) == left


async def test_speech_engine_respells_and_falls_back(caplog) -> None:  # type: ignore[no-untyped-def]
    sent: list[str] = []

    class Good:
        name = "good"

        async def synthesize(self, text: str) -> tuple[bytes, str]:
            sent.append(text)
            return b"RIFFwav", "audio/wav"

    class Broken:
        name = "broken"

        async def synthesize(self, text: str) -> tuple[bytes, str]:
            raise RuntimeError("no voice file")

    speech = await SpeechEngine(Good()).render("**Basil** here.")
    assert speech.text == "Tactwell here." and speech.spoken_text == "Tactwell here." and sent == ["Tactwell here."]
    engine = SpeechEngine(Broken())
    fallback = await engine.render("Basil")
    assert fallback.audio is None and fallback.mime == "text/plain" and "no voice file" in engine.last_error
    assert engine.name == "broken"
    # a stand-in voice is never silent in the log: which one spoke, and when it was the browser's own
    assert "broken failed (RuntimeError: no voice file); browser says this one instead" in caplog.text
    assert "browser voice reads it" in caplog.text


async def test_piper_with_fake_voice(tmp_path) -> None:  # type: ignore[no-untyped-def]
    class NewVoice:
        def synthesize_wav(self, text: str, wav: wave.Wave_write) -> None:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(22050)
            wav.writeframes(b"\x00\x00" * len(text))

    class OldVoice:
        def synthesize(self, text: str, wav: wave.Wave_write) -> None:
            NewVoice().synthesize_wav(text, wav)

    for voice in (NewVoice(), OldVoice()):
        audio, mime = await PiperTTS("unused", voice_obj=voice).synthesize("Bahzil")
        assert is_wav(audio) and mime == "audio/wav"
    with pytest.raises((RuntimeError, FileNotFoundError)):
        PiperTTS(str(tmp_path / "missing.onnx")).voice


async def test_elevenlabs_with_fake_server() -> None:
    seen: dict[str, Any] = {}

    async def handler(request: web.Request) -> web.Response:
        seen["key"] = request.headers.get("xi-api-key")
        seen["voice"] = request.match_info["voice"]
        seen["body"] = await request.json()
        if seen["body"]["text"] == "fail":
            return web.Response(status=401, text="bad key")
        return web.Response(body=b"ID3mp3", content_type="audio/mpeg")

    app = web.Application()
    app.router.add_post("/v1/text-to-speech/{voice}", handler)
    server = TestServer(app)
    await server.start_server()
    try:
        url = f"http://{server.host}:{server.port}/v1/text-to-speech/{{voice}}"
        tts = ElevenLabsTTS("key123", "voiceA", url=url)
        audio, mime = await tts.synthesize("Bahzil here")
        assert audio == b"ID3mp3" and mime == "audio/mpeg"
        assert seen == {"key": "key123", "voice": "voiceA",
                        "body": {"text": "Bahzil here", "model_id": "eleven_v4_turbo",
                                 "voice_settings": {"speed": 1.0}}}  # the real-time model that acts
        with pytest.raises(RuntimeError, match="401"):
            await tts.synthesize("fail")
    finally:
        await server.close()
    with pytest.raises(ValueError):
        ElevenLabsTTS("", "voice")


def test_build_tts_choices(monkeypatch) -> None:
    monkeypatch.setattr("basil.voice.tts._piper_ready", lambda voice: True)
    base = dict(elevenlabs_api_key="k", elevenlabs_voice_id="v", elevenlabs_model="m", piper_voice="p.onnx")
    assert build_tts(SimpleNamespace(tts_backend="elevenlabs", **base)).name == "elevenlabs"
    assert build_tts(SimpleNamespace(tts_backend="piper", **base)).name == "piper"
    assert build_tts(SimpleNamespace(tts_backend="browser", **base)).name == "browser"
    no_key = dict(base, elevenlabs_api_key="")
    assert build_tts(SimpleNamespace(tts_backend="elevenlabs", **no_key)).name == "browser"


# ------------------------------------------------------------------ STT
async def test_whisper_with_fake_model(monkeypatch: pytest.MonkeyPatch) -> None:
    import basil.voice.stt as stt_mod

    monkeypatch.setattr(stt_mod, "_faster_whisper_loads", lambda: True)

    class Model:
        def transcribe(self, audio: Any, **kwargs: Any) -> tuple[list[Any], Any]:
            assert kwargs["language"] == "en" and "Tactwell" in kwargs["initial_prompt"]
            return [SimpleNamespace(text=" Hey Bazil, "), SimpleNamespace(text="lights off ")], None

    assert await WhisperSTT(model_obj=Model()).transcribe(b"RIFF") == "Hey Bazil, lights off"
    assert WhisperSTT(device="cuda").compute_type == "float16"

    # A real WAV is decoded here and handed over as 16 kHz samples: faster-whisper's PyAV decoder broke
    # every voice turn when PyAV's open() lost an argument.
    import io
    import wave

    import numpy as np

    seen: list[Any] = []

    class Strict:
        def transcribe(self, audio: Any, **kwargs: Any) -> tuple[list[Any], Any]:
            seen.append(audio)
            return [SimpleNamespace(text="what time is it")], None

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100)
        w.writeframes((np.sin(np.arange(44100) / 20) * 8000).astype(np.int16).tobytes())
    assert await WhisperSTT(model_obj=Strict()).transcribe(buf.getvalue()) == "what time is it"
    assert isinstance(seen[0], np.ndarray) and seen[0].dtype == np.float32 and abs(len(seen[0]) - 16000) <= 1
    with pytest.raises(STTUnavailable):
        await NullSTT().transcribe(b"")
    assert isinstance(build_stt("faster-whisper", "base.en", "cpu"), WhisperSTT)
    assert isinstance(build_stt("none", "base.en", "cpu"), NullSTT)


# ------------------------------------------------------------------ pipeline
@pytest.mark.parametrize("text,pin", [
    ("confirm pin 4 2 1 9", "4219"), ("confirm pin four two one nine", "4219"), ("code: 2468 please", "2468"),
    ("approve skill weather pin oh one two", "012"), ("unlock the door", None), ("pin please", None),
])
def test_extract_pin(text: str, pin: str | None) -> None:
    assert extract_pin(text) == pin


class FakeBrain:
    def __init__(self, reply: str = "On it.", fail: bool = False, available: bool = True) -> None:
        self.reply, self.fail, self.available = reply, fail, available
        self.asked: list[dict[str, Any]] = []
        self.turns: dict[str, int] = {}
        self.ran: list[dict[str, Any]] = []  # the tools behind the reply: an answer that says "done" needs one

    async def ask(self, text: str, session: str, source: str, room: str) -> Any:
        self.asked.append({"text": text, "session": session, "source": source, "room": room})
        if self.fail:
            raise RuntimeError("api down")
        return SimpleNamespace(text=self.reply, tool_calls=self.ran)

    def current_turn(self, session: str) -> int:
        return self.turns.get(session, 0)


class FakeSTT:
    def __init__(self, text: str | Exception) -> None:
        self.text = text

    async def transcribe(self, audio: bytes) -> str:
        if isinstance(self.text, Exception):
            raise self.text
        return self.text


class FakeSkills:
    def __init__(self) -> None:
        self.approved: list[str] = []
        self.skills = {n: SimpleNamespace(sha256="abc", status="invalid" if n == "broken" else "pending")
                       for n in ("weather_report", "bad", "broken", "flaky", "gym_log")}

    def scan(self) -> None:
        pass

    async def approve(self, name: str, approver: str, reviewed: str) -> dict[str, Any]:
        if reviewed != self.skills[name].sha256:
            raise ValueError(f"skill '{name}' changed since you read it")
        if name == "bad":
            raise ValueError("it failed validation")
        self.approved.append(name)
        return {"error": "boom"} if name == "flaky" else {"ok": True}


def make(bus, brain=None, stt=None, **kwargs):  # type: ignore[no-untyped-def]
    now = [1000.0]
    speakers = SimulatedSpeakers(bus)
    pipe = VoicePipeline(bus, brain or FakeBrain(), stt or FakeSTT(""), SpeechEngine(BrowserTTS()), speakers,
                         time_fn=lambda: now[0], **kwargs)
    return pipe, speakers, now


async def test_push_to_talk_goes_to_brain_and_speaks_bahzil(bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus)
    brain = FakeBrain("Basil here. Lights are off.")
    brain.ran = [{"name": "set_light", "ok": True, "result": {"room": "kitchen", "on": False}}]
    pipe, speakers, _ = make(bus, brain, FakeSTT("turn off the lights"))
    result = await pipe.handle_audio(pcm_to_wav(np.zeros(1600)), room="kitchen")
    assert result.handled_by == "brain" and brain.asked[0] == {"text": "turn off the lights", "session": "voice:kitchen",
                                                               "source": "voice", "room": "kitchen"}
    said = rec.of("voice.say")[0]
    assert said["text"] == "Tactwell here. Lights are off." and said["spoken_text"] == "Tactwell here. Lights are off."
    assert speakers.history[-1]["text"] == "Tactwell here. Lights are off."  # the public name, no respelling needed
    assert rec.of("voice.listening")[0]["wav"] is True
    assert rec.of("voice.transcript")[0]["text"] == "turn off the lights"
    assert "speaker.stop" in rec.topics()  # barge-in
    assert (await pipe.handle_audio(b"")).handled_by == "ignored"


async def test_wake_word_required_and_follow_up(bus) -> None:  # type: ignore[no-untyped-def]
    brain = FakeBrain()
    pipe, _, now = make(bus, brain)
    assert (await pipe.handle_text("what time is it", require_wake=True)).handled_by == "ignored"
    wake = await pipe.handle_text("Hey Bazil", require_wake=True)
    assert wake.reply == "Yes?" and wake.handled_by == "command"
    follow = await pipe.handle_text("what time is it", require_wake=True)
    assert follow.handled_by == "brain" and brain.asked[-1]["text"] == "what time is it"
    now[0] += 60
    assert (await pipe.handle_text("and tomorrow", require_wake=True)).handled_by == "ignored"
    direct = await pipe.handle_text("Basil, set a timer", require_wake=True, speak=False)
    assert brain.asked[-1]["text"] == "set a timer" and direct.spoken == {}
    assert (await pipe.handle_text("   ")).handled_by == "ignored"


async def test_stt_failures(bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus, "voice.error")
    pipe, _, _ = make(bus, stt=NullSTT())
    off = await pipe.handle_audio(b"RIFF....WAVE")
    assert off.handled_by == "error" and "Typing works" in off.reply and "pip" not in off.reply
    pipe2, _, _ = make(bus, stt=FakeSTT(RuntimeError("corrupt")))
    bad = await pipe2.handle_audio(b"data")
    assert bad.reply == "I couldn't make that out." and len(rec.events) == 2


async def test_brain_failure_messages(bus) -> None:  # type: ignore[no-untyped-def]
    pipe, _, _ = make(bus, FakeBrain(fail=True))
    assert "snag" in (await pipe.handle_text("hello")).reply
    pipe2, _, _ = make(bus, FakeBrain(fail=True, available=False))
    result = await pipe2.handle_text("hello")
    assert result.handled_by == "error" and "API key" in result.reply


async def test_stop_and_cancel_commands(bus) -> None:  # type: ignore[no-untyped-def]
    cm = ConfirmationManager()
    brain = FakeBrain()
    pipe, speakers, _ = make(bus, brain, confirmations=cm)

    async def run() -> str:
        return "ran"

    cm.request("unlock", "unlock the front door", {}, run)
    cm.request("open", "open the garage", {}, run)
    stop = await pipe.handle_text("stop")
    assert stop.handled_by == "command" and stop.reply == "" and len(cm.list_pending()) == 2
    cancel = await pipe.handle_text("Basil, cancel")
    assert cancel.reply == "Cancelled 2 pending actions." and cm.list_pending() == []
    assert (await pipe.handle_text("never mind")).reply == ""
    assert brain.asked == []


async def test_voice_confirm_needs_later_turn_or_pin(bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus, "confirmation.done")
    cm = ConfirmationManager()
    brain = FakeBrain()
    pipe, _, _ = make(bus, brain, confirmations=cm)
    ran: list[str] = []

    async def unlock() -> str:
        ran.append("unlocked")
        return "ok"

    assert (await pipe.handle_text("confirm")).reply == "There's nothing waiting for confirmation."
    action = cm.request("unlock", "unlock the front door", {}, unlock, turn_id=3, session="voice:living_room")
    brain.turns["voice:living_room"] = 3
    done = await pipe.handle_text("Basil, confirm")
    assert done.reply == "Done. Unlock the front door." and ran == ["unlocked"]
    assert rec.of("confirmation.done")[0]["id"] == action.id

    pinned = ConfirmationManager(hash_pin("4219"))
    pipe2, _, _ = make(bus, brain, confirmations=pinned)
    a1 = pinned.request("open", "open the garage", {}, unlock, session="voice:living_room")
    pinned.request("unlock", "unlock the back door", {}, unlock, session="voice:living_room")
    assert "More than one" in (await pipe2.handle_text("confirm")).reply
    assert (await pipe2.handle_text(f"confirm {a1.id} pin 1 1 1 1")).reply == "That PIN is not right."
    ok = await pipe2.handle_text(f"go ahead {a1.id} pin four two one nine")
    assert ok.reply == "Done. Open the garage." and len(pinned.list_pending()) == 1


async def test_voice_skill_approval(bus) -> None:  # type: ignore[no-untyped-def]
    skills, pinned = FakeSkills(), ConfirmationManager(pin_hash=hash_pin("2468"))
    open_, _, _ = make(bus, skills=skills, confirmations=ConfirmationManager())  # no PIN set: never by voice
    assert "needs a PIN" in (await open_.handle_text("approve skill weather report")).reply and skills.approved == []
    pipe, _, _ = make(bus, skills=skills, pin_hash=hash_pin("2468"), confirmations=pinned)
    pin = "confirm pin 2 4 6 8"

    async def approve(said: str) -> str:
        asked = await pipe.handle_text(f"approve skill {said}")
        assert "say confirm and your PIN" in asked.reply
        return (await pipe.handle_text(pin)).reply

    # asking approves nothing, even with the PIN in the same breath (SR15)
    await pipe.handle_text("approve skill weather report pin 2 4 6 8")
    assert skills.approved == [] and len(pinned.list_pending()) == 1
    assert (await pipe.handle_text(pin)).reply == "Approved weather report. It's live."
    assert skills.approved == ["weather_report"]
    assert "don't have" in (await pipe.handle_text("approve skill unknown")).reply
    assert "safety checks" in (await pipe.handle_text("approve skill broken")).reply
    assert "can't approve" in await approve("bad")
    assert "test run failed: boom" in await approve("the flaky".removeprefix("the "))

    await pipe.handle_text("approve skill gym log")
    skills.skills["gym_log"].sha256 = "edited"  # the file changed after the user asked
    assert "changed since" in (await pipe.handle_text(pin)).reply
    assert "gym_log" not in skills.approved


# ------------------------------------------------------------------ local mic
async def test_local_mic_listener_with_fake_sounddevice(bus) -> None:  # type: ignore[no-untyped-def]
    brain = FakeBrain("Ready.")
    pipe, _, _ = make(bus, brain, FakeSTT("Basil what's on today"))
    streams: list[Any] = []

    class Stream:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs, self.running = kwargs, False
            streams.append(self)

        def start(self) -> None:
            self.running = True

        def stop(self) -> None:
            self.running = False

        def close(self) -> None:
            pass

    listener = LocalMicListener(pipe, room="gym", vad=EnergyVAD(silence_ms=300, min_speech_ms=200),
                                sd_module=SimpleNamespace(InputStream=Stream))
    speech = (0.2 * np.sin(np.linspace(0, 400, 16000))).astype(np.float32)
    silence = np.zeros(8000, dtype=np.float32)
    results = await listener.feed(np.concatenate([speech, silence]))
    assert results[0]["handled_by"] == "brain" and brain.asked[0]["text"] == "what's on today"
    pipe._last_heard = ("", 0.0)  # the same words again on purpose (a second copy within 5 s is dropped)

    listener.start()
    stream = streams[0]
    assert stream.running and stream.kwargs["samplerate"] == 16000
    stream.kwargs["callback"](np.concatenate([speech, silence]).reshape(-1, 1), 24000, None, "overflow")
    for _ in range(50):
        await asyncio.sleep(0.01)
        if len(brain.asked) == 2:
            break
    assert len(brain.asked) == 2 and brain.asked[1]["room"] == "gym"
    await listener.stop()
    assert not stream.running


async def test_music_goes_down_before_basil_speaks(bus) -> None:  # type: ignore[no-untyped-def]
    order: list[str] = []

    class Duck:
        async def prepare(self) -> None:
            order.append("prepare")

        async def duck(self, seconds: float) -> None:
            order.append(f"duck {seconds:.1f}")

    rec = Recorder(bus, "speaker.play")
    pipe, speakers, _ = make(bus)
    pipe.duck = Duck()
    bus.subscribe("speaker.play", lambda e: order.append("speak"))
    await pipe.say("Your package is on the porch now.", room="kitchen")  # 7 words, no clip: about 2.7 seconds
    assert order == ["prepare", "duck 2.7", "speak"] and rec.of("speaker.play")

    class Broken:
        async def prepare(self) -> None:
            raise RuntimeError("spotify down")

        async def duck(self, seconds: float) -> None:
            raise RuntimeError("spotify down")

    pipe.duck = Broken()
    assert (await pipe.say("Still talking.", room="kitchen"))["spoken"] is True  # never in the way of his voice


async def test_say_survives_a_room_without_a_speaker(bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus, "voice.say")
    pipe, speakers, _ = make(bus, FakeBrain("It's 7:24."))
    result = await pipe.handle_text("what time is it", room="attic")
    assert result.handled_by == "brain" and result.spoken["spoken"] is False and "attic" in result.spoken["error"]
    assert rec.of("voice.say")[0]["text"] == "It's 7:24." and speakers.history == []


def test_sound_alike_words_dont_wake_him() -> None:
    from basil.voice.wakeword import WakeWordMatcher

    wake = WakeWordMatcher()
    for said in ("Hey Hazel, come here", "Hey Brazil", "Brazil won the match two to one", "Hey Basin Street"):
        assert not wake.match(said)[0], said
    for said in ("Hey Basil, what time is it?", "Basel, did you copy?", "Hey Bazil"):
        assert wake.match(said)[0], said


def test_talk_about_the_herb_doesnt_wake_him() -> None:
    from basil.voice.wakeword import WakeWordMatcher

    wake = WakeWordMatcher()
    for said in ("Basil plants hate the cold, bring it inside tonight", "Basil and tomato is still my favorite sandwich",
                 "Basil leaves go on last"):
        assert not wake.match(said)[0], said
    for said in ("Basil, and tomorrow?", "Basil. Plants need water, remind me.", "Hey Basil and then lights off",
                 "Basil what time is it", "Basil"):
        assert wake.match(said)[0], said


def test_the_mics_100_ms_blocks_count_as_100_ms() -> None:
    import numpy as np

    from basil.voice.audio import EnergyVAD

    vad = EnergyVAD(floor_start=0, max_speech_s=15.0)
    block = np.full(1600, 0.1, dtype=np.float32)  # what the PC mic sends
    done: list = []
    blocks = 0
    while not done:
        done = vad.feed(block)
        blocks += 1
    assert blocks == 150  # 15 s of talking, not 12.5
    assert 15.0 <= len(done[0]) / 16000 < 15.1


def test_default_piper_without_package_or_voice_falls_back_to_browser(tmp_path):
    from types import SimpleNamespace

    from basil.voice.tts import BrowserTTS, build_tts

    s = SimpleNamespace(tts_backend="piper", piper_voice=str(tmp_path / "missing.onnx"), voice_lines=str(tmp_path))
    assert isinstance(build_tts(s).backend, BrowserTTS)
