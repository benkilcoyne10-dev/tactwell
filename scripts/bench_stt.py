"""Basil's ears, measured: Whisper base.en (his ears until Nov 29) against Parakeet TDT 0.6B v2 (his ears since),
both exactly as Basil runs them, on sentences in Kokoro voices through a pretend office: a short reverb, the EMEET's
quiet level for the user's voice, and music with a voice in it (Spotify with lyrics).

    .venv\\Scripts\\python.exe scripts\\bench_stt.py          everyday sentences (~2 min, nothing plays)
    .venv\\Scripts\\python.exe scripts\\bench_stt.py --owner    what Whisper got wrong from the user on Nov 29, and his names
    -v prints every sentence

Nov 29, 2026 on DUMMY (Parakeet with 8 threads), everyday sentences, share of words wrong:
    quiet office        whisper base.en   5.1%      parakeet   1.7%
    music 10 dB under   whisper base.en  15.2%      parakeet   7.6%
    music  5 dB under   whisper base.en  32.5%      parakeet  27.8%   (why the music dips to a tenth while he listens)
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
RATE = 16000
rng = np.random.default_rng(7)

from kokoro_onnx import Kokoro  # noqa: E402

from basil.voice import stt as stt_mod  # noqa: E402

kokoro = Kokoro(str(next(p for p in [BASE / "voices/kokoro/kokoro-v1.0.int8.onnx", BASE / "voices/kokoro/kokoro-v1.0.onnx"]
                         if p.exists())), str(BASE / "voices/kokoro/voices-v1.0.bin"))

EVERYDAY = [
    "Hey Basil, what's on my calendar today?",
    "I overslept church because of the air mattress, and that was only my first night, you silly goose.",
    "Mostly my mom, and an Uber to work.",
    "Remind me to call Pat after lunch tomorrow.",
    "Turn the music down a little and tell me how I slept last night.",
    "Can you text Nia that the movers come on Tuesday?",
    "Hey Basil.",
    "What's my readiness this morning, and should I go for a run?",
]
# What the user meant on Nov 29 where Whisper base heard something else ("skid claw", "keep club busy", "the e-mail device",
# "time for my packages coming to that", "yesterday goose"), and the names Basil has to get right. Second item: how
# Kokoro is told to say it, when the spelling would make it say it wrong.
OWNER = [
    ("Mostly my mom. Let's get a ride to work.", None),
    ("Just keep Claude busy.", None),
    ("I'm talking into the EMEET device.", "I'm talking into the E-Meet device."),
    ("What time are my packages coming today?", None),
    ("I overslept church because of the air mattress, and that was only my first night, you silly goose.", None),
    ("Hey Basil, tell Claude to fix the mic.", None),
    ("Play some music on the Edifier.", None),
    ("Is the EMEET connected to the tablet?", "Is the E-Meet connected to the tablet?"),
    ("How long is the drive from Maple Avenue to work?", None),
    ("Turn the Edifier down a little.", None),
    ("Ask Claude what changed overnight.", None),
    ("Hey Basil, is Maple ready for the move?", None),
]
NAMES = ["basil", "claude", "emeet", "edifier", "maple"]
LYRICS = ("I keep driving down this road at night, the city lights are calling out my name, "
          "and every time I close my eyes I see you standing in the rain")
owner = "--owner" in sys.argv
SENTENCES = OWNER if owner else [(s, None) for s in EVERYDAY]
VOICES = ["am_michael", "am_adam", "am_echo", "am_eric"] if owner else ["am_michael", "am_adam", "am_echo"]


def tts(text: str, voice: str) -> np.ndarray:
    samples, sr = kokoro.create(text, voice=voice, speed=1.05, lang="en-us")
    return np.interp(np.arange(0, len(samples), sr / RATE), np.arange(len(samples)), samples).astype(np.float32)


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x ** 2))) or 1e-9


def room(x: np.ndarray) -> np.ndarray:
    """An office ~1.5 m from a speakerphone: a short decaying reverb tail and a dull top end."""
    n = int(0.35 * RATE)
    ir = rng.standard_normal(n).astype(np.float32) * np.exp(-np.arange(n) / (0.07 * RATE)).astype(np.float32)
    ir[0] = 6.0
    y = np.convolve(x, ir)[: len(x) + n // 2].astype(np.float32)
    return np.convolve(y, np.ones(3, np.float32) / 3, mode="same")


lyric_voice = tts(LYRICS, "af_bella")


def music(n: int) -> np.ndarray:
    t = np.arange(n) / RATE
    out = np.zeros(n, dtype=np.float32)
    for start in range(0, n, RATE // 2):
        seg = slice(start, min(n, start + RATE // 2))
        for hz in rng.choice([110, 147, 196, 220, 247, 262, 294, 330, 392], 3, replace=False):
            out[seg] += np.sin(2 * np.pi * hz * t[seg]).astype(np.float32)
    beat = (np.sin(2 * np.pi * 2 * t) > 0.95).astype(np.float32) * rng.standard_normal(n).astype(np.float32)
    out = out / rms(out) + beat * 0.8
    start = int(rng.integers(0, max(1, len(lyric_voice) - n)))
    voc = np.resize(lyric_voice[start:start + n], n)
    out = out / rms(out) + voc / rms(voc) * 0.9
    return out / rms(out)


def scene(speech: np.ndarray, snr_db: float | None) -> np.ndarray:
    pad = np.zeros(int(0.4 * RATE), np.float32)
    x = room(np.concatenate([pad, speech, pad]))
    x = x / rms(x) * 0.03  # the EMEET's level for the user's voice (0.026-0.036 in basil.log)
    if snr_db is not None:
        x = x + music(len(x)) * (0.03 / 10 ** (snr_db / 20))
    return np.clip(x, -1, 1).astype(np.float32)


def words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower().replace("'", "").replace("-", ""))


def letters(s: str) -> str:
    return re.sub(r"[^a-z]", "", s.lower())


def wer(ref: str, hyp: str) -> tuple[int, int]:
    r, h = words(ref), words(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev, d[j] = d[j], cur
    return d[len(h)], len(r)


whisper = stt_mod.WhisperSTT("base.en", "cpu")
parakeet = stt_mod.ParakeetSTT()
whisper.warm()
parakeet.warm()
assert not parakeet.broken, parakeet.broken


def run_whisper(x: np.ndarray) -> str:
    segs, _ = whisper.model.transcribe(x, language="en", beam_size=1, vad_filter=True,
                                       initial_prompt="Basil, the home assistant. Hey Basil.")
    return " ".join(s.text.strip() for s in segs).strip()


def run_parakeet(x: np.ndarray) -> str:
    voiced = parakeet._voiced(x)
    if voiced.size == 0:
        return ""
    return stt_mod.names_spelled(stt_mod.basil_spelled(str(parakeet.model.recognize(voiced, sample_rate=RATE))))


models = {"whisper base.en": run_whisper, "parakeet v2": run_parakeet}
conditions = ({"quiet office": None, "music 15 dB under": 15.0, "music 10 dB under": 10.0} if owner else
              {"quiet office": None, "music 10 dB under": 10.0, "music 5 dB under": 5.0})
totals = {(m, c): [0, 0, 0.0, 0] for m in models for c in conditions}
names = {(m, n): [0, 0] for m in models for n in NAMES}
misheard: dict[str, dict[str, int]] = {n: {} for n in NAMES}
show = "-v" in sys.argv
clips = [(ref, v, tts(said or ref, v)) for ref, said in SENTENCES for v in VOICES]
for cname, snr in conditions.items():
    for text, voice, speech in clips:
        x = scene(speech, snr)
        for m, fn in models.items():
            t0 = time.perf_counter()
            hyp = fn(x)
            dt = time.perf_counter() - t0
            e, n = wer(text, hyp)
            tot = totals[(m, cname)]
            tot[0], tot[1], tot[2], tot[3] = tot[0] + e, tot[1] + n, tot[2] + dt, tot[3] + 1
            for name in NAMES:
                if name in letters(text):
                    names[(m, name)][1] += 1
                    if name in letters(hyp):
                        names[(m, name)][0] += 1
                    elif m.startswith("parakeet"):
                        misheard[name][hyp] = misheard[name].get(hyp, 0) + 1
            if show or (e and m.startswith("parakeet")):
                print(f"  [{cname:17}] {m:15} {voice:10} {e}/{n} {dt:.2f}s  {hyp}")

print(f"\n{'condition':20} {'model':16} {'words wrong':>16} {'avg time':>9}")
for cname in conditions:
    for m in models:
        e, n, dt, k = totals[(m, cname)]
        print(f"{cname:20} {m:16} {e:4}/{n:<4} {100 * e / n:5.1f}% {dt / k:8.2f}s")
if owner:
    print(f"\n{'name':10}" + "".join(f"{m:>18}" for m in models))
    for name in NAMES:
        print(f"{name:10}" + "".join(f"{names[(m, name)][0]:>12}/{names[(m, name)][1]:<5}" for m in models))
    for name, heard in misheard.items():
        for hyp, k in sorted(heard.items(), key=lambda kv: -kv[1])[:4]:
            print(f"  parakeet missed {name!r} ({k}x): {hyp}")
