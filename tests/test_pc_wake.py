"""The PC's ears (the speakerphone on this PC): a Vosk gate wakes on "hey basil" so Whisper only hears what follows,
the transcript still has to carry the wake word, and Basil never answers his own voice from the main speaker."""
from __future__ import annotations

import asyncio
import io
import json
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from basil.voice.local_mic import LocalMicListener
from basil.voice.turns import VoskWakeGate, WakeGate, build_wake_gate, wake_phrase


def test_the_wake_needs_both_words() -> None:
    assert wake_phrase("hey basil") and wake_phrase("okay basil what's up") and wake_phrase("Hey, Basil!")
    assert not wake_phrase("basil") and not wake_phrase("hey") and not wake_phrase("") and not wake_phrase("heybasil")


class FakeRecognizer:
    """Each 100 ms frame gets the next (finished?, text) step, the way Vosk reports partial and final results."""

    def __init__(self, steps: list[tuple[bool, str]]) -> None:
        self.steps = steps
        self.now: tuple[bool, str] = (False, "")

    def AcceptWaveform(self, data: bytes) -> bool:  # noqa: N802 - Vosk's name
        self.now = self.steps.pop(0) if self.steps else (False, "")
        return self.now[0]

    def PartialResult(self) -> str:  # noqa: N802
        return json.dumps({"partial": self.now[1]})

    def Result(self) -> str:  # noqa: N802
        return json.dumps({"text": self.now[1]})


def test_the_vosk_gate_arms_on_a_guess_and_is_sure_on_a_finished_phrase() -> None:
    now = [100.0]
    rec = FakeRecognizer([(False, "[unk]"), (False, "basil"), (False, "hey basil"), (True, "hey basil [unk]")])
    gate = VoskWakeGate("unused", window_s=6.0, recognizer=rec, clock=lambda: now[0])
    tenth = np.zeros(1600, dtype=np.float32)
    assert gate.feed(tenth) is False and gate.feed(tenth) is False  # noise, then "basil" alone
    assert gate.feed(tenth) is True and gate.armed() and not gate.confirmed()  # mid-phrase: armed, not sure
    assert gate.feed(tenth) is True and gate.confirmed()  # "hey basil", then a pause
    now[0] += 7
    assert not gate.armed() and not gate.confirmed()
    assert VoskWakeGate.confirm is True  # unconfirmed, Whisper still has to hear "Basil"
    plants = VoskWakeGate("unused", recognizer=FakeRecognizer([(True, "basil [unk]")]), clock=lambda: now[0])
    assert plants.feed(tenth) is False and not plants.confirmed()  # "the basil plants..." never wakes it


class SureGate:
    confirm = True

    def feed(self, chunk: np.ndarray) -> bool:
        return False

    def armed(self) -> bool:
        return True

    def confirmed(self) -> bool:
        return True

    def disarm(self) -> None:
        pass


@pytest.mark.asyncio
async def test_a_phrase_vosk_finished_doesnt_need_whisper_to_repeat_it() -> None:
    p = Pipeline()
    mic = LocalMicListener(p, vad=EveryChunkIsAnUtterance(), wake_gate=SureGate())  # type: ignore[arg-type]
    await mic.feed(np.zeros(1600, dtype=np.float32))
    # the words needn't repeat a finished "hey basil", but without the name they're checked first (a song's "hey
    # baby" is heard whole too)
    assert p.calls == [False] and p.checks == [True]


def test_build_picks_the_gate_from_what_the_setting_points_at(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(VoskWakeGate, "recognizer", object())
    monkeypatch.setattr(WakeGate, "model", object())
    vosk = tmp_path / "vosk-small"
    (vosk / "am").mkdir(parents=True)
    onnx = tmp_path / "basil.onnx"
    onnx.write_bytes(b"x")
    assert isinstance(build_wake_gate(str(vosk)), VoskWakeGate)
    assert isinstance(build_wake_gate(str(onnx)), WakeGate)
    assert build_wake_gate(str(tmp_path / "missing")) is None and build_wake_gate("") is None


def test_a_damaged_model_falls_back_to_transcript_matching(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(self: object) -> None:
        raise RuntimeError("bad model file")

    monkeypatch.setattr(VoskWakeGate, "recognizer", property(broken))
    monkeypatch.setattr(WakeGate, "model", property(broken))
    vosk = tmp_path / "vosk-small"
    (vosk / "am").mkdir(parents=True)
    onnx = tmp_path / "basil.onnx"
    onnx.write_bytes(b"x")
    assert build_wake_gate(str(vosk)) is None and build_wake_gate(str(onnx)) is None


@pytest.fixture(autouse=True)
def _no_parking(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests feed 0.1 s clips; holding a short "hey basil" for the rest has its own test below."""
    monkeypatch.setattr(LocalMicListener, "PARK_S", 0.0)


class Speakers:
    busy_until = 0.0
    conv_until = 0.0


class Pipeline:
    def __init__(self) -> None:
        self.speakers = Speakers()
        self._awake_until: dict[str, float] = {}
        self.calls: list[bool] = []
        self.checks: list[bool] = []

    def _time(self) -> float:
        return time.time()

    async def handle_audio(self, wav: bytes, room: str = "", require_wake: bool = True, implicit: bool = False,
                           wake_check: bool = False, **kw: Any) -> Any:
        self.calls.append(require_wake)
        self.checks.append(wake_check)

        class R:
            def to_dict(self) -> dict[str, Any]:
                return {}
        return R()

    checks: list[bool]


class EveryChunkIsAnUtterance:
    def feed(self, chunk: np.ndarray) -> list[np.ndarray]:
        return [chunk]


class ArmedGate:
    confirm = True

    def __init__(self) -> None:
        self.on = True

    def feed(self, chunk: np.ndarray) -> bool:
        return False

    def armed(self) -> bool:
        return self.on

    def disarm(self) -> None:
        self.on = False


@pytest.mark.asyncio
async def test_a_woken_utterance_still_needs_the_wake_word_in_its_transcript() -> None:
    p = Pipeline()
    mic = LocalMicListener(p, vad=EveryChunkIsAnUtterance(), wake_gate=ArmedGate())  # type: ignore[arg-type]
    await mic.feed(np.zeros(1600, dtype=np.float32))
    assert p.calls == [True]
    await mic.feed(np.zeros(1600, dtype=np.float32))  # disarmed, no follow-up: not even transcribed
    assert p.calls == [True]
    p._awake_until["living_room"] = time.time() + 5  # right after a reply: no wake word needed
    await mic.feed(np.zeros(1600, dtype=np.float32))
    assert p.calls == [True, False]


@pytest.mark.asyncio
async def test_basil_never_answers_his_own_voice() -> None:
    p = Pipeline()
    p._awake_until["living_room"] = time.time() + 5  # the follow-up window is exactly when an echo would get in
    mic = LocalMicListener(p, vad=EveryChunkIsAnUtterance(), wake_gate=ArmedGate())  # type: ignore[arg-type]
    p.speakers.busy_until = time.monotonic() + 2  # the main speaker is still saying the reply
    await mic.feed(np.zeros(1600, dtype=np.float32))
    assert p.calls == []
    p.speakers.busy_until = time.monotonic() - 1  # finished a second ago: past the tail
    await mic.feed(np.zeros(1600, dtype=np.float32))
    assert p.calls == [False]


class LateGate(ArmedGate):
    """Vosk can fire a beat after "Hey Basil," has already gone by as its own utterance."""

    def __init__(self) -> None:
        self.on = False


@pytest.mark.asyncio
async def test_a_sentence_split_at_the_comma_is_heard_whole() -> None:
    heard: list[int] = []

    class P(Pipeline):
        async def handle_audio(self, wav: bytes, room: str = "", require_wake: bool = True, **kw: Any) -> Any:
            heard.append(len(wav))
            return await super().handle_audio(wav, room, require_wake)

    p = P()
    gate = LateGate()
    mic = LocalMicListener(p, vad=EveryChunkIsAnUtterance(), wake_gate=gate)  # type: ignore[arg-type]
    await mic.feed(np.zeros(8000, dtype=np.float32))  # "Hey Basil," : the gate hasn't fired yet
    assert p.calls == []
    gate.on = True  # ...now it has
    await mic.feed(np.zeros(8000, dtype=np.float32))  # "what time is it?" right after
    assert p.calls == [True] and heard[0] > 16000 * 2 * 0.9  # both halves went to Whisper together (~1 s)
    gate.on = True
    mic._held = (time.monotonic() - 10, np.zeros(8000, dtype=np.float32))  # an old, unrelated bit of talk
    await mic.feed(np.zeros(8000, dtype=np.float32))
    assert heard[1] < 16000 * 2 * 0.6  # not glued on


@pytest.mark.asyncio
async def test_a_clip_that_overlapped_basils_voice_is_dropped_even_after_he_stops() -> None:
    p = Pipeline()
    p._awake_until["living_room"] = time.time() + 5
    mic = LocalMicListener(p, vad=EveryChunkIsAnUtterance(), wake_gate=ArmedGate())  # type: ignore[arg-type]
    # Basil stopped 1 s ago (past the tail), but this 3-second clip started while he was still talking
    p.speakers.busy_until = time.monotonic() - 1.0
    await mic.feed(np.zeros(48000, dtype=np.float32))
    assert p.calls == []


class Once:
    """A VAD that hears one utterance, then nothing."""
    speaking = False

    def __init__(self) -> None:
        self.n = 0

    def feed(self, chunk: np.ndarray) -> list[np.ndarray]:
        self.n += 1
        return [chunk] if self.n == 1 else []


@pytest.mark.asyncio
async def test_hey_basil_a_breath_then_the_question_is_one_sentence() -> None:
    """"Hey Basil," a breath, and the recording was cut there; Basil said "Yes?" over the rest of
    the sentence, which was then dropped as his own voice. When Whisper hears a bare "Hey Basil." the PC mic now
    waits a moment for the question, and says "Yes?" only if none starts."""
    sent: list[dict[str, Any]] = []
    yes: list[str] = []

    class P(Pipeline):
        async def handle_audio(self, wav: bytes, room: str = "", require_wake: bool = True, implicit: bool = False,
                               hold_wake: bool = False, **kw: Any) -> Any:
            sent.append({"require_wake": require_wake, "hold_wake": hold_wake})

            class R:
                def to_dict(self) -> dict[str, Any]:
                    return {"handled_by": "wake_only" if hold_wake else "brain"}
            return R()

        async def acknowledge(self, room: str) -> None:
            yes.append(room)

    p = P()
    mic = LocalMicListener(p, vad=EveryChunkIsAnUtterance(), wake_gate=ArmedGate())  # type: ignore[arg-type]
    mic.PARK_S = 0.3
    await mic.feed(np.zeros(16000, dtype=np.float32))  # "Hey Basil," : a bare wake, so no "Yes?" yet
    await mic.feed(np.zeros(24000, dtype=np.float32))  # the question right after: asked for, straight in
    assert sent == [{"require_wake": True, "hold_wake": True}, {"require_wake": False, "hold_wake": False}]
    assert yes == []

    alone = LocalMicListener(p, vad=Once(), wake_gate=ArmedGate())  # type: ignore[arg-type]
    alone.PARK_S = 0.05
    await alone.feed(np.zeros(16000, dtype=np.float32))  # "Hey Basil." and nothing after
    assert yes == []
    await asyncio.sleep(0.1)
    await alone.feed(np.zeros(1600, dtype=np.float32))
    assert yes == ["living_room"]  # nobody asked anything: now Basil says "Yes?"


def test_basils_sentences_flow_into_one_standing_stream() -> None:
    """"some words like the first one are cut off". A fresh stream per sentence lost each sentence's start
    while the speakerphone woke up; one stream stays open, starts with a moment of silence, and plays silence in between."""
    from basil.hal.simulator import StandingStream

    s = StandingStream()  # no device: just the queue
    lead = int(StandingStream.RATE * StandingStream.LEAD_S)
    took = s.play(np.ones(24000, dtype=np.float32), 24000)  # 1 s at 24 kHz, resampled to 48 kHz
    assert took == pytest.approx(StandingStream.LEAD_S + 1.0, abs=0.01)
    out = np.full(lead + 100, 9.0, dtype=np.float32)
    s.fill(out, len(out))
    assert not out[:lead].any() and (out[lead:] == 1.0).all()  # silence first, then the sentence from its first sample
    rest = np.full(StandingStream.RATE * 2, 9.0, dtype=np.float32)
    s.fill(rest, len(rest))
    assert (rest[: StandingStream.RATE - 100] == 1.0).all() and not rest[StandingStream.RATE:].any()  # then silence
    s.play(np.ones(4800, dtype=np.float32), 48000)
    s.clear()  # "stop": what's queued goes
    after = np.full(100, 9.0, dtype=np.float32)
    s.fill(after, 100)
    assert not after.any()


@pytest.mark.asyncio
async def test_a_tone_says_hey_basil_was_heard() -> None:
    """Like the tablet's beep: The user hears at once that he was heard and asks, instead of waiting for "Yes?"."""
    from basil.events import EventBus
    from basil.hal.simulator import SimulatedSpeakers, wake_chime, wav_seconds

    assert 0.1 < wav_seconds(wake_chime()) < 0.3
    spk = SimulatedSpeakers(EventBus())
    assert spk.chime() is False  # no conversation speaker: nothing to play it on
    spk.conversation_device = "desk mic"
    played: list[str] = []
    spk._play_on = lambda clip, name, *a: played.append(name)  # type: ignore[assignment]
    assert spk.chime() is True and spk.conv_until > time.monotonic()
    for _ in range(50):
        if played:
            break
        await asyncio.sleep(0.02)
    assert played == ["desk mic"]

    class Fired(SureGate):
        def feed(self, chunk: np.ndarray) -> bool:
            return True

    tones: list[int] = []
    p = Pipeline()
    p.speakers.chime = lambda: tones.append(1)  # type: ignore[attr-defined]
    mic = LocalMicListener(p, vad=EveryChunkIsAnUtterance(), wake_gate=Fired())  # type: ignore[arg-type]
    for _ in range(4):  # Vosk reports the same phrase on several chunks in a row
        await mic.feed(np.zeros(1600, dtype=np.float32))
    assert tones == [1]  # one tone per wake


@pytest.mark.asyncio
async def test_stopping_when_nothing_plays_never_hides_owners_question() -> None:
    """Every "Hey Basil" stops Basil (barge-in), and the stop set "talking until now" even when
    nothing was playing, so the question the user was already asking was dropped as Basil's own voice three times."""
    from basil.events import EventBus
    from basil.hal.simulator import SimulatedSpeakers

    spk = SimulatedSpeakers(EventBus())
    spk.local_fn = lambda: {"name": "desk speaker D12"}  # the main speaker on Bluetooth, as on this PC
    spk._stop_play = lambda: None  # type: ignore[assignment]
    spk.conversation_device = "desk mic"
    spk._play_on = lambda clip, name, *a: None  # type: ignore[assignment]
    await spk.stop(None)  # "Hey Basil": nothing was playing
    assert spk.busy_until < time.monotonic() - 1 and spk.conv_until < time.monotonic() - 1
    p = Pipeline()
    p.speakers = spk  # type: ignore[assignment]
    p._awake_until["living_room"] = time.time() + 10
    mic = LocalMicListener(p, vad=EveryChunkIsAnUtterance(), wake_gate=ArmedGate())  # type: ignore[arg-type]
    await mic.feed(np.zeros(25600, dtype=np.float32))  # his 1.6 s question, begun just before the stop
    assert len(p.calls) == 1
    spk.busy_until = time.monotonic() + 5  # really saying something on the main speaker: a stop cuts it to now
    await spk.stop(None)
    assert spk.busy_until <= time.monotonic()


@pytest.mark.asyncio
async def test_owner_can_start_talking_over_basils_yes() -> None:
    """Basil's answers to the PC mic play on the speakerphone, which cancels its own sound: only a sound that ended while he
    was still talking is dropped. Anything that started during the main speaker (which it can't cancel) still is."""
    p = Pipeline()
    p._awake_until["living_room"] = time.time() + 10
    mic = LocalMicListener(p, vad=EveryChunkIsAnUtterance(), wake_gate=ArmedGate())  # type: ignore[arg-type]
    p.speakers.conv_until = time.monotonic() - 0.2  # "Yes?" on the speakerphone ended a moment ago
    await mic.feed(np.zeros(32000, dtype=np.float32))  # a 2 s question that began during it
    assert len(p.calls) == 1
    p.speakers.conv_until = time.monotonic() + 1  # still talking on the speakerphone: a sound ending now is his
    await mic.feed(np.zeros(8000, dtype=np.float32))
    assert len(p.calls) == 1


def test_basil_knows_his_own_words_coming_back() -> None:
    from basil.voice.pipeline import VoicePipeline

    vp = VoicePipeline.__new__(VoicePipeline)
    vp._last_reply = {"living_room": "So it is. First night at the new place, and it's thirty-six and clear outside."}
    assert vp.own_echo("So it is. First night at the new place, it's 36 and clear outside.", "living_room")
    vp._last_reply = {"living_room": "It's 8:47 PM."}
    assert vp.own_echo("It's 8.47 p.m.", "living_room")
    assert not vp.own_echo("What about tomorrow morning?", "living_room")  # a real follow-up
    assert not vp.own_echo("It's 8:47 PM.", "kitchen")  # another room's mic heard nothing of it
    assert not vp.own_echo("Yes.", "living_room")  # too short to judge
    # A long story is full of little words; the user's next request shares them, not their order
    from basil.voice.wakeword import WakeWordMatcher

    vp.wake = WakeWordMatcher()
    vp._last_reply = {"living_room": "Here's a long story about a goose who took a job in logistics and told me "
                                     "all about it, a long time ago, in a small town."}
    assert not vp.own_echo("Tell me a long story.", "living_room")  # by single words, 100% his
    assert not vp.own_echo("Hey Basil, tell me a long story.", "living_room")  # his wake: always his


def _wav(seconds: float, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(rate * seconds))
    return buf.getvalue()


@pytest.mark.asyncio
async def test_answers_to_the_pc_mic_play_on_its_own_speakerphone() -> None:
    """The PC's desk mic is two-way (its mic and its speaker); the main speaker is music and announcements."""
    from basil.events import EventBus
    from basil.hal.simulator import PC_MIC_CLIENT, SimulatedSpeakers

    spk = SimulatedSpeakers(EventBus())
    spk.conversation_device = "desk mic"
    played: list[tuple[int, str]] = []
    spk._play_on = lambda clip, name, *a: played.append((len(clip), name))  # type: ignore[assignment]
    spk._play = lambda clip: played.append((len(clip), "default"))  # type: ignore[assignment]
    spk.local_fn = lambda: {"name": "desk speaker D12"}
    await spk.speak("living_room", "It's 8:47.", audio=_wav(1.0), client=PC_MIC_CLIENT)
    await spk.speak(None, "Dinner's ready.", audio=_wav(1.0))  # an announcement: the speakerphone too
    for _ in range(50):
        if len(played) == 2:
            break
        await asyncio.sleep(0.02)
    assert sorted(name for _, name in played) == ["desk mic", "desk mic"]
    assert spk.conv_until > time.monotonic()  # the PC mic knows he's talking (the speakerphone cancels its echo)


@pytest.mark.asyncio
async def test_the_pc_mic_marks_its_turns_so_the_answer_comes_back_to_it() -> None:
    from basil.hal.simulator import PC_MIC_CLIENT
    from basil.voice.pipeline import CURRENT_CLIENT

    seen: list[str | None] = []

    class P(Pipeline):
        async def handle_audio(self, wav: bytes, room: str = "", require_wake: bool = True, **kw: Any) -> Any:
            seen.append(CURRENT_CLIENT.get())
            return await super().handle_audio(wav, room, require_wake)

    mic = LocalMicListener(P(), vad=EveryChunkIsAnUtterance(), wake_gate=SureGate())  # type: ignore[arg-type]
    await mic.feed(np.zeros(1600, dtype=np.float32))
    assert seen == [PC_MIC_CLIENT] and CURRENT_CLIENT.get() is None


def test_music_lifts_the_speech_lines_so_a_question_still_ends() -> None:
    """Spotify on the main speaker sat at about 0.03 on the speakerphone, over the fixed end-of-speech line (0.012), so
    a recording never ended until its cap. The lines follow the room's own level now."""
    from basil.voice.audio import EnergyVAD

    rng = np.random.default_rng(7)

    def sound(level: float, seconds: float) -> np.ndarray:
        x = rng.standard_normal(int(16000 * seconds)).astype(np.float32)
        return x / np.sqrt(np.mean(x ** 2)) * level

    vad = EnergyVAD(silence_ms=300, max_speech_s=15.0)
    first = vad.feed(sound(0.03, 6.0))  # music starting in a quiet room: one long piece at most, then it's the room
    assert len(first) <= 1 and (not first or len(first[0]) / 16000 < 5.5)
    done = vad.feed(np.concatenate([sound(0.03, 1.0), sound(0.09, 1.5), sound(0.03, 1.5)]))
    assert len(done) == 1 and 1.4 < len(done[0]) / 16000 < 2.5  # The user, over the music, ending at his pause
    start, stop = vad.lines()
    assert 0.04 < start < 0.07 and 0.03 < stop < 0.045  # lifted by the music
    quiet = EnergyVAD(silence_ms=300)
    quiet.feed(sound(0.0002, 2.0))
    assert quiet.lines() == (0.02, 0.012)  # a quiet room keeps the usual lines


@pytest.mark.asyncio
async def test_hey_basil_turns_the_music_down_once_parakeet_hears_it() -> None:
    """Like a smart speaker: a real "hey basil" turns Spotify on the main speaker down for the question.: a song set off Vosk six times in seven
    minutes, so the last couple of seconds go through Parakeet first, and only "hey basil" in them moves the music."""
    from basil.voice.wakeword import WakeWordMatcher

    async def run(heard: str) -> list[Any]:
        calls: list[Any] = []

        class Duck:
            async def prepare(self) -> None:
                calls.append("prepare")

            async def duck(self, seconds: float) -> None:
                calls.append(("duck", seconds))

        class Fired(SureGate):
            def feed(self, chunk: np.ndarray) -> bool:
                return True

        class Ears:
            async def transcribe(self, audio: bytes) -> str:
                calls.append("checked")
                return heard

        p = Pipeline()
        p.duck, p.stt, p.wake = Duck(), Ears(), WakeWordMatcher()  # type: ignore[attr-defined]
        mic = LocalMicListener(p, vad=EveryChunkIsAnUtterance(), wake_gate=Fired())  # type: ignore[arg-type]
        mic.CHECK_AFTER_S = 0.0  # (live: 0.7 s, for the rest of "hey ba-")
        mic._loop = asyncio.get_running_loop()
        await mic.feed(np.zeros(1600, dtype=np.float32))
        await mic.feed(np.zeros(1600, dtype=np.float32))  # one check per wake, not one per chunk
        await asyncio.sleep(0.05)
        return calls

    assert await run("Hey Basil, what's the weather?") == ["checked", "prepare", ("duck", LocalMicListener.DUCK_FOR_S)]
    assert await run("Hey baby, hey baby, I'm basically yours.") == ["checked"]  # the song: the music stays put


@pytest.mark.asyncio
async def test_with_a_song_on_the_tone_waits_for_parakeet() -> None:
    """A line of the song set off Vosk and the "I heard you" tone played on the speakerphone before the check
    found no "hey basil" in it. With a song on, the tone plays only once Parakeet hears the phrase; with none, a phrase
    Vosk finished still gets it at once."""
    from basil.voice.wakeword import WakeWordMatcher

    async def tones_for(heard: str, song: bool) -> list[str]:
        tones: list[str] = []

        class Fired(SureGate):
            def feed(self, chunk: np.ndarray) -> bool:
                return True

        class Ears:
            async def transcribe(self, audio: bytes) -> str:
                tones.append("checked")
                return heard

        p = Pipeline()
        p.stt, p.wake = Ears(), WakeWordMatcher()  # type: ignore[attr-defined]
        p.song_playing = lambda: song  # type: ignore[attr-defined]
        p.music_near_station = lambda station: False  # type: ignore[attr-defined]  # the main speaker in another room
        p.speakers.chime = lambda: tones.append("tone")  # type: ignore[attr-defined]
        mic = LocalMicListener(p, vad=EveryChunkIsAnUtterance(), wake_gate=Fired())  # type: ignore[arg-type]
        mic.CHECK_AFTER_S = 0.0
        mic._loop = asyncio.get_running_loop()
        for _ in range(3):  # Vosk reports one phrase on several chunks
            await mic.feed(np.zeros(1600, dtype=np.float32))
        await asyncio.sleep(0.05)
        return tones

    assert await tones_for("Oh, everything is an eye.", song=True) == ["checked"]  # a lyric: no tone
    assert await tones_for("Hey Basil, what time is it?", song=True) == ["checked", "tone"]
    assert await tones_for("Hey Basil, what time is it?", song=False) == ["tone"]  # at once, no check needed


@pytest.mark.asyncio
async def test_the_pc_mic_leaves_a_wake_to_the_station_that_heard_it_louder() -> None:
    """The user at the tablet, and the PC's desk mic in the office answered him. The PC's own wakes go to the
    station arbiter with how loud they were, and a wake the tablet heard louder is left to the tablet."""
    from basil.voice.stations import StationArbiter

    class Fired(SureGate):
        def feed(self, chunk: np.ndarray) -> bool:
            return True

    arb = StationArbiter()
    heard = LocalMicListener(Pipeline(), vad=EveryChunkIsAnUtterance(), wake_gate=Fired())  # type: ignore[arg-type]
    heard.arbiter = arb
    await heard.feed(np.full(1600, 0.05, dtype=np.float32))
    assert arb._wakes["pc"][1] == pytest.approx(0.05, abs=1e-3)  # it told the arbiter how loud "hey basil" was

    p = Pipeline()
    mic = LocalMicListener(p, vad=EveryChunkIsAnUtterance(), wake_gate=SureGate())  # type: ignore[arg-type]
    mic.arbiter = louder_tablet = StationArbiter()
    louder_tablet.woke("tablet", 0.2)
    louder_tablet.woke("pc", 0.01)
    await mic.feed(np.zeros(1600, dtype=np.float32))
    assert p.calls == []  # the tablet answers: nothing here was even transcribed
    mic.arbiter = louder_pc = StationArbiter()
    louder_pc.woke("pc", 0.05)
    louder_pc.woke("tablet", 0.01)
    await mic.feed(np.zeros(1600, dtype=np.float32))
    assert len(p.calls) == 1  # nearer the PC: the PC answers


@pytest.mark.asyncio
async def test_a_follow_up_on_the_pc_is_marked_so_basil_can_check_who_it_was_for() -> None:
    seen: list[dict[str, Any]] = []

    class P(Pipeline):
        async def handle_audio(self, wav: bytes, room: str = "", require_wake: bool = True, **kw: Any) -> Any:
            seen.append({"require_wake": require_wake, **kw})
            return await super().handle_audio(wav, room, require_wake)

    class Quiet(SureGate):
        def armed(self) -> bool:
            return False  # no "hey basil" this time

    p = P()
    p._awake_until["living_room"] = time.time() + 5  # Basil just answered: the follow-up window is open
    mic = LocalMicListener(p, vad=EveryChunkIsAnUtterance(), wake_gate=Quiet())  # type: ignore[arg-type]
    await mic.feed(np.zeros(1600, dtype=np.float32))
    assert seen == [{"require_wake": False, "implicit": True}]


async def test_a_huds_follow_up_clip_is_checked_for_who_it_was_meant_for(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from tests.test_phone_app import make

    basil, client = await make(settings, clock, "and the weekend", "unused")
    seen: list[dict[str, Any]] = []
    real = basil.voice.handle_audio

    async def spy(audio: bytes, room: str = "living_room", require_wake: bool = False, **kw: Any) -> Any:
        seen.append({"require_wake": require_wake, **kw})
        return await real(audio, room=room, require_wake=require_wake, **kw)

    basil.voice.handle_audio = spy  # type: ignore[method-assign]
    try:
        await client.post("/api/voice?room=living_room&client=phone-hud&follow=1", data=b"RIFFclip")
        await client.post("/api/voice?room=living_room&client=phone-hud", data=b"RIFFtalk")
        await client.post("/api/voice?room=living_room&client=phone-hud&pressed=1", data=b"RIFFheld")
        assert seen == [{"require_wake": False, "implicit": True}, {"require_wake": False}, {"require_wake": False, "pressed": True}]
    finally:
        await client.close()
        await basil.stop()


async def test_a_hud_on_this_pc_stays_off_the_mic_while_the_pc_listens(settings, clock) -> None:  # type: ignore[no-untyped-def]
    """The HUD in Chrome on this PC was always listening too; Chrome's auto-gain turned the quiet office (and
    what was left of Spotify) into 20 s clips back to back, each one transcribed. While the PC's own listener runs,
    an always-listening clip from a HUD on this PC is turned away untouched; Talk pressed there still works."""
    from tests.test_phone_app import make

    basil, client = await make(settings, clock, "up in the clouds", "unused")
    heard: list[bytes] = []

    class Counting:
        async def transcribe(self, audio: bytes) -> str:
            heard.append(audio)
            return "up in the clouds"

    basil.voice.stt = Counting()
    try:
        basil.mic = object()  # the PC's own listener is running
        out = await (await client.post("/api/voice?room=living_room&client=pc-hud&wake=1", data=b"RIFFclip")).json()
        assert out["handled_by"] == "pc_mic" and heard == []
        assert (await client.post("/api/voice?room=living_room&client=pc-hud", data=b"RIFFtalk")).status == 200
        assert heard == [b"RIFFtalk"]  # Talk pressed on that HUD is a real request
        basil.mic = None  # no listener of its own: the HUD's ears are the PC's ears again
        await client.post("/api/voice?room=living_room&client=pc-hud&wake=1", data=b"RIFFclip2")
        assert heard[-1] == b"RIFFclip2"
        assert (await (await client.get("/api/state")).json())["pc_mic"] is False
    finally:
        basil.mic = None
        await client.close()
        await basil.stop()


@pytest.mark.asyncio
async def test_the_pc_speaker_says_how_long_it_will_be_talking() -> None:
    from basil.hal.simulator import SimulatedSpeakers, wav_seconds
    from basil.events import EventBus

    assert wav_seconds(_wav(1.5)) == pytest.approx(1.5) and wav_seconds(b"not a wav") == 0.0
    spk = SimulatedSpeakers(EventBus(), local_playback=True)
    spk._play = lambda clip: None  # type: ignore[assignment]
    spk._stop_play = lambda: None  # type: ignore[assignment]
    start = time.monotonic()
    await spk.speak("living_room", "Hello", audio=_wav(2.0))
    assert start + 2.3 <= spk.busy_until <= time.monotonic() + 2.4  # 2 s of clip + the Bluetooth speaker's delay
    await spk.stop()
    assert spk.busy_until <= time.monotonic()  # cut short: listening again at once


def test_his_words_long_after_the_reply_or_by_push_to_talk_are_not_an_echo():
    from basil.voice.pipeline import VoicePipeline

    now = [1000.0]
    vp = VoicePipeline(None, None, None, None, None, time_fn=lambda: now[0])
    vp._last_reply["living_room"] = "Do you want me to turn off the porch light?"  # 10 words: 5 s + 8 s tail
    assert vp.own_echo("Turn off the porch light.", "living_room")
    now[0] += 12
    assert vp.own_echo("Turn off the porch light.", "living_room")
    now[0] += 2
    assert not vp.own_echo("Turn off the porch light.", "living_room")


@pytest.mark.asyncio
async def test_a_phrase_reported_on_several_chunks_wakes_the_rest_of_basil_once() -> None:
    """Wake refractory audit (Dec 15): the gate reports one "hey basil" on every chunk it holds; the tone and the
    warm-up each count it once, and a new wake after a quiet gap counts again."""
    class Fired(SureGate):
        def feed(self, chunk: np.ndarray) -> bool:
            return True

    woke: list[int] = []
    p = Pipeline()
    p.speakers.chime = lambda: None  # type: ignore[attr-defined]
    mic = LocalMicListener(p, vad=EveryChunkIsAnUtterance(), wake_gate=Fired())  # type: ignore[arg-type]
    mic.on_wake = lambda: woke.append(1)
    chunk = np.full(1600, 0.1, dtype=np.float32)
    for _ in range(6):
        await mic.feed(chunk)
    assert woke == [1]
    mic._woke_called_at -= mic.WAKE_AGAIN_S + 1  # a quiet gap later: a new wake
    await mic.feed(chunk)
    assert woke == [1, 1]
