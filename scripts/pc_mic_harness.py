"""Real speech through DUMMY's real ears: Kokoro voices saying "Hey Basil", a pause, then a question, fed in real time
through LocalMicListener (the production VAD and the Vosk wake gate) into the real VoicePipeline with Basil's real
speech-to-text (Parakeet; --whisper for Whisper base). Only the brain, the voice and the speakers are fakes, so
nothing plays and nothing is billed."""
from __future__ import annotations

import asyncio
import io
import logging
import sys
import time
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, r"C:\Users\user\basil")
from kokoro_onnx import Kokoro  # noqa: E402

from basil.events import EventBus  # noqa: E402
from basil.voice.local_mic import LocalMicListener  # noqa: E402
from basil.voice.pipeline import VoicePipeline  # noqa: E402
from basil.voice.stt import WhisperSTT, build_stt  # noqa: E402
from basil.voice.turns import build_wake_gate  # noqa: E402
from basil.voice.wakeword import WakeWordMatcher  # noqa: E402

RATE = 16000
BASE = Path(r"C:\Users\user\basil")
log_lines: list[str] = []


class Grab(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith("basil.voice"):
            log_lines.append(f"    {record.getMessage()}")


logging.basicConfig(level=logging.WARNING)
for name in ("basil.voice.local_mic", "basil.voice.pipeline"):
    lg = logging.getLogger(name)
    lg.setLevel(logging.INFO)
    lg.addHandler(Grab())

kokoro = Kokoro(str(next(p for p in [BASE / "voices/kokoro/kokoro-v1.0.int8.onnx", BASE / "voices/kokoro/kokoro-v1.0.onnx"]
                         if p.exists())), str(BASE / "voices/kokoro/voices-v1.0.bin"))


def say(text: str, voice: str = "am_michael", level: float = 0.05) -> np.ndarray:
    samples, sr = kokoro.create(text, voice=voice, speed=1.0, lang="en-us")
    x = np.interp(np.arange(0, len(samples), sr / RATE), np.arange(len(samples)), samples).astype(np.float32)
    return x / max(1e-6, float(np.sqrt(np.mean(x ** 2)))) * level


def silence(s: float) -> np.ndarray:
    return np.zeros(int(RATE * s), dtype=np.float32)


rng = np.random.default_rng(3)


def music(n: int, level: float = 0.025) -> np.ndarray:
    """A stand-in for Spotify on the Edifier as the EMEET hears it: chords changing every half second, plus hiss."""
    t = np.arange(n) / RATE
    out = np.zeros(n, dtype=np.float32)
    for start in range(0, n, RATE // 2):
        seg = slice(start, min(n, start + RATE // 2))
        for hz in rng.choice([196, 220, 247, 262, 294, 330, 349, 392, 440], 3, replace=False):
            out[seg] += np.sin(2 * np.pi * hz * t[seg]).astype(np.float32)
    out += rng.standard_normal(n).astype(np.float32) * 0.6
    return out / float(np.sqrt(np.mean(out ** 2))) * level


def wav(seconds: float) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(b"\x00\x00" * int(22050 * seconds))
    return buf.getvalue()


def real_speakers(bus: EventBus, t0: list[float]) -> tuple[object, list[str]]:
    """Basil's own speaker code set up the way DUMMY is: the Edifier on Bluetooth for announcements, the EMEET for
    conversation; only the sound itself is faked (each clip "plays" for its length on the player thread). A fake
    speaker here once hid a real bug (Nov 28: stop() marked "talking until now" and dropped the user's question)."""
    from basil.hal.simulator import SimulatedSpeakers, wav_seconds

    said: list[str] = []
    spk = SimulatedSpeakers(bus)
    spk.conversation_device = "EMEET"
    spk.local_fn = lambda: {"name": "EDIFIER D12"}
    spk._play_on = lambda clip, name: time.sleep(wav_seconds(clip))  # type: ignore[assignment]
    spk._play = lambda clip: None  # type: ignore[assignment]
    spk._stop_play = lambda: None  # type: ignore[assignment]
    bus.subscribe("speaker.play", lambda e: said.append(f"{time.monotonic() - t0[0]:5.1f}s Basil: {e.data['text']}"))
    chime = spk.chime

    def tone() -> bool:
        said.append(f"{time.monotonic() - t0[0]:5.1f}s (tone)")
        return chime()

    spk.chime = tone  # type: ignore[method-assign]
    if "--old-stop" in sys.argv:  # what stop() did before 11:30 PM Nov 28, to show the harness catches it
        async def old_stop(room=None) -> None:  # noqa: ANN001
            spk.busy_until = time.monotonic()

        spk.stop = old_stop  # type: ignore[method-assign]
    return spk, said


class TTS:
    name = "browser"

    async def render(self, text: str):  # noqa: ANN201
        seconds = 0.5 if text == "Yes?" else 8.0 if "long version" in text else 2.0
        return SimpleNamespace(text=text, spoken_text=text, audio=wav(seconds), mime="audio/wav")


class Brain:
    available = True

    def __init__(self) -> None:
        self.asked: list[str] = []
        outer = self

        class Messages:
            async def create(self, **kw):  # noqa: ANN003, ANN202
                heard = kw["messages"][0]["content"]
                # the small model's call, roughly: room talk about the dog, a song's lines, aren't for Basil
                verdict = ("other" if any(w in heard.lower() for w in ("dog", "baby", "driving down", "city lights"))
                           else "basil")
                outer.asked.append(f"(who-was-it-for check: {verdict})")
                return SimpleNamespace(content=[SimpleNamespace(text=verdict)], usage=None)

        self.client = SimpleNamespace(messages=Messages())

    async def ask(self, text: str, session: str, source: str, room: str):  # noqa: ANN201
        self.asked.append(f"brain asked: {text!r}")
        return SimpleNamespace(text="Here's the long version of it." if "long" in text.lower() else "Sure, here you go.")

    def current_turn(self, session: str) -> int:
        return 0


# Basil's own ears: Parakeet since Nov 29 (Whisper base behind it); --whisper hears with Whisper base alone, as before
STT = WhisperSTT(model="base.en", device="cpu") if "--whisper" in sys.argv else build_stt("parakeet", "base.en", "cpu")
STT.warm()


async def run(name: str, signal: np.ndarray, with_music: bool, near: str = "pc") -> None:
    """``near``: Settings' "Edifier's room" (pc: the song is by the desk, as with surround on)."""
    log_lines.clear()
    full = np.concatenate([silence(2.0), signal, silence(7.0)])
    if with_music:
        full = full + music(len(full))
    bus, t0, brain = EventBus(), [time.monotonic()], Brain()
    speakers, said = real_speakers(bus, t0)
    pipe = VoicePipeline(bus, brain, STT, TTS(), speakers, None, None, WakeWordMatcher(), follow_up_s=8.0)

    class Music:
        """Spotify as Basil sees it, the Edifier in this room: each dip on the timeline (Nov 29, 11:08: "basil keeps
        turning my music down ... and I'm not talking to it")."""

        async def prepare(self) -> None:
            pass

        async def duck(self, seconds: float) -> None:
            said.append(f"{time.monotonic() - t0[0]:5.1f}s (music to a third, {seconds:.0f} s)")

        async def listen(self, seconds: float) -> None:
            said.append(f"{time.monotonic() - t0[0]:5.1f}s (music to a tenth, {seconds:.0f} s)")

    pipe.duck, pipe.music_near = Music(), near
    mic = LocalMicListener(pipe, wake_gate=build_wake_gate(str(BASE / "models/vosk-small-en-us")))
    mic._loop = asyncio.get_running_loop()
    consumer = asyncio.create_task(mic._run())
    t0[0] = time.monotonic()
    for i in range(0, len(full), 1600):
        mic._queue.put_nowait(full[i:i + 1600])
        await asyncio.sleep(0.1)
    while not mic._queue.empty():
        await asyncio.sleep(0.1)
    await asyncio.sleep(0.5)
    consumer.cancel()
    print(f"\n=== {name} {'(with music)' if with_music else '(quiet room)'} [Edifier's room: {near}]")
    for line in said + brain.asked:
        print("   ", line)
    for line in log_lines:
        print(line)


async def main() -> None:
    wake, q, room = say("Hey Basil."), say("What time is it?"), say("Did you feed the dog yet?", voice="am_adam")
    # a song with words close to the wake phrase and nobody talking (Nov 29: keep lyrics out, no false wakes)
    lyrics = say("Hey baby, hey baby, I'm basically yours tonight. Say hey, baby, say hey.", voice="af_bella",
                 level=0.04)
    sung = say("I keep driving down this road at night, and the city lights are calling out my name.",
               voice="af_bella", level=0.03)  # a verse at a third, loud at the desk
    cases = {
        "one breath": say("Hey Basil, what time is it?"),
        "pause 0.8 s": np.concatenate([wake, silence(0.8), q]),
        "pause 1.6 s": np.concatenate([wake, silence(1.6), q]),
        "pause 3.5 s (waits for Yes?)": np.concatenate([wake, silence(3.5), q]),
        "answer, then room talk": np.concatenate([say("Hey Basil, what time is it?"), silence(4.0), room]),
        # Nov 29: Basil answers for 8 s; 3 s in, the user cuts in. A "hey basil" stops him (once Parakeet hears it), and
        # so does plain talk with the Edifier elsewhere (once it reads as meant for him)
        "hey basil over his answer": np.concatenate([say("Hey Basil, tell me the long story."), silence(3.0),
                                                     say("Hey Basil, what time is it?")]),
        "talking over his answer": (np.concatenate([say("Hey Basil, tell me the long story."), silence(3.0),
                                                    say("Actually, never mind. What's on tomorrow?")]), "none"),
        # the review of Nov 29: with the song by the desk (surround on), sung vocals over his answer must not cut
        # him off: he finishes, and the lyrics aren't answered
        "lyrics over his answer": np.concatenate([say("Hey Basil, tell me the long story."), silence(2.5), sung,
                                                  silence(1.0), sung]),
        "a song that says hey baby": np.concatenate([lyrics, silence(1.0), lyrics]),
    }
    only = [a for a in sys.argv[1:] if not a.startswith("--")]
    for with_music in (False, True):
        for name, case in cases.items():
            if only and not any(o in name for o in only):
                continue
            sig, near = case if isinstance(case, tuple) else (case, "pc")
            await run(name, sig, with_music, near)


asyncio.run(main())
