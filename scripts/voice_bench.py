"""End of speech to first sound, step by step, on the same clips every time, with nothing played out loud.

    .venv\\Scripts\\python.exe -B scripts\\voice_bench.py [--runs 2] [--out file.json] [--clips DIR] [--model tactwell-fast]

What runs is the shipping local stack, in this process, against a throwaway data folder:
  end of speech  the hands-free mic's own turn detection (EnergyVAD + Silero + Smart Turn, as app.py builds it), fed the
                 clip in 100 ms blocks; the time from the last spoken sample to the clip being handed over (audio time
                 waited plus the detector's own compute)
  hearing        Parakeet on the clip
  thinking       the words in, to the first clip's text being cut from the reply (the local model, or an instant answer)
  voice          rendering that first clip (Kokoro)
  first sound    the clip handed to the speaker, which here is a null device: it keeps the time and drops the audio

Clips are made once with Kokoro (a different voice from the reply's) into ``--clips`` and reused, so "before" and
"after" hear the same audio. The models are read from the main checkout's ``models`` and ``voices`` folders (nothing is
downloaded); Ollama must already have ``--model``. Prints one line per clip and a p50/p95 table; ``--out`` writes it all.
"""
from __future__ import annotations

import argparse
import asyncio
import io
import json
import math
import os
import statistics
import sys
import tempfile
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
# the models live in the main checkout (a worktree has none); override with BASIL_MODELS_HOME
HOME = Path(os.environ.get("BASIL_MODELS_HOME", str(BASE if (BASE / "models").is_dir() else Path.home() / "basil")))
RATE = 16000
BLOCK = 1600  # 100 ms, the mic's own block size
CLIP_VOICE = "am_michael"

# the same mix as a voice day: instant answers, house commands, and questions for the model
SENTENCES = [
    "What time is it?",
    "Set a timer for ten minutes.",
    "Turn on the kitchen light.",
    "What's on my list today?",
    "Remind me to call the dentist at three.",
    "How's the house looking?",
    "Add milk to my tasks.",
    "What should I make for dinner tonight?",
    "Give me one good reason to go for a run.",
    "What's a quick way to fall asleep faster?",
    "Tell me something interesting about octopuses.",
    "How long should I rest between sets?",
    "Explain what a heat pump does in one sentence.",
    "I'm tired. Anything I can skip today?",
    "Turn the living room lights off.",
    "What did I ask you to remember about the car?",
    "Write a one line note that the plumber comes Friday.",
    "Is it worth getting a standing desk?",
    "How do I say thank you in Japanese?",
    "Good morning. What's first?",
]


def _resample(audio: np.ndarray, src: int, dst: int = RATE) -> np.ndarray:
    n = round(len(audio) * dst / src)
    return np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype(np.float32)


def make_clips(folder: Path) -> list[dict[str, Any]]:
    folder.mkdir(parents=True, exist_ok=True)
    index = folder / "clips.json"
    if index.is_file():
        clips = json.loads(index.read_text(encoding="utf-8"))
        if [c["text"] for c in clips] == SENTENCES:
            return clips
    from kokoro_onnx import Kokoro

    kk = Kokoro(str(HOME / "voices/kokoro/kokoro-v1.0.int8.onnx"), str(HOME / "voices/kokoro/voices-v1.0.bin"))
    rng = np.random.default_rng(7)
    clips = []
    for i, text in enumerate(SENTENCES):
        samples, rate = kk.create(text, voice=CLIP_VOICE, speed=1.0, lang="en-us")
        speech = _resample(np.asarray(samples, dtype=np.float32), rate) * 0.5  # a voice across a desk, not shouted
        # Kokoro's own lead-in and tail are near silent: the spoken part is where the level is
        loud = np.flatnonzero(np.abs(speech) > 0.01)
        speech = speech[max(0, loud[0] - 160):loud[-1] + 160] if len(loud) else speech
        lead, tail = rng.normal(0, 0.002, int(0.8 * RATE)), rng.normal(0, 0.002, int(3.0 * RATE))
        audio = np.concatenate([lead, speech + rng.normal(0, 0.002, len(speech)), tail]).astype(np.float32)
        name = f"clip{i:02d}.wav"
        with wave.open(str(folder / name), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE)
            w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
        clips.append({"file": name, "text": text, "speech_end": len(lead) + len(speech)})
    index.write_text(json.dumps(clips, indent=1), encoding="utf-8")
    return clips


def read_clip(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def end_of_speech(audio: np.ndarray, speech_end: int, vad: Any) -> tuple[np.ndarray | None, float]:
    """The clip through the mic's turn detection: (the utterance, ms from the last spoken sample until it was out)."""
    compute = 0.0
    for start in range(0, len(audio), BLOCK):
        block = audio[start:start + BLOCK]
        t0 = time.perf_counter()
        done = vad.feed(block)
        took = time.perf_counter() - t0
        if start + len(block) > speech_end:
            compute += took
        if done:
            waited = (start + len(block) - speech_end) / RATE
            return done[0], round(1000 * (waited + compute))
    return None, float("nan")


def build_vad() -> Any:
    from basil.voice.audio import EnergyVAD
    from basil.voice.turns import build_silero_vad, build_smart_turn

    smart = build_smart_turn(str(HOME / "models/smart-turn-v3.2-cpu.onnx"))
    silero = build_silero_vad(str(HOME / "models/silero_vad.onnx"))
    return EnergyVAD(end_of_turn=smart, silence_ms=300 if smart else 700, pre_roll_ms=450, voice_check=silero)


def wav_bytes(audio: np.ndarray) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
    return buf.getvalue()


def mute() -> None:
    """No sound from this process, ever: every way the app reaches a speaker is replaced before it is built."""
    from basil.hal import simulator

    def silent(*_: Any, **__: Any) -> None:
        return None

    for name in ("play_locally", "play_on_device", "stop_locally", "stop_device_playback"):
        setattr(simulator, name, silent)

    async def null_speak(self: Any, room: Any, text: str, audio: bytes | None = None, *a: Any, **k: Any) -> dict:
        return {"room": room, "text": text, "has_audio": bool(audio), "spoken": True}

    simulator.SimulatedSpeakers.speak = null_speak  # type: ignore[method-assign]
    simulator.SimulatedSpeakers.chime = lambda self: False  # type: ignore[method-assign]


async def build_app(data: Path, model: str) -> Any:
    mute()
    from basil.app import BasilApp
    from basil.config import Settings

    s = Settings(data_dir=data / "data", workspace_dir=data / "data" / "workspace", skills_dir=data / "data" / "skills",
                 seed_profile=str(data / "no_profile.yaml"), mcp_config=str(data / "no_mcp.json"),
                 mindmap_seed=str(data / "no_mindmap.json"), home_layout=str(data / "no_layout.json"),
                 google_credentials=str(data / "no_google.json"), google_token=str(data / "data" / "google_token.json"),
                 garmin_tokenstore=str(data / "data" / "garmin"), ha_entity_map=str(data / "no_ha.json"),
                 google_provider="fixture", timezone="America/Chicago",
                 stt_backend="parakeet", tts_backend="kokoro",
                 kokoro_model=str(HOME / "voices/kokoro/kokoro-v1.0.onnx"),
                 kokoro_voices=str(HOME / "voices/kokoro/voices-v1.0.bin"),
                 local_llm_url="http://127.0.0.1:11434/v1", local_llm_model=model)
    s.ensure_dirs()
    app = BasilApp(s, None, background=False, mcp_config={})
    app.db.set_setting("brain.mode", "local")  # no key: what a fresh install runs on (localfirst.setup does the same)
    app.db.set_setting("brain.background", "local")
    await app.start()
    return app


class Marks:
    """The times one turn passes each step (perf_counter)."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.heard = self.stt_done = self.first_cut = self.first_sound = None
        self.spoken: list[str] = []


def instrument(app: Any, marks: Marks) -> None:
    stt, tts, speakers = app.voice.stt, app.voice.tts, app.voice.speakers
    transcribe, render = stt.transcribe, tts.render

    async def timed_transcribe(audio: bytes) -> str:
        text = await transcribe(audio)
        marks.stt_done = time.perf_counter()
        return text

    async def timed_render(text: str, *a: Any, **k: Any) -> Any:
        if marks.first_cut is None:
            marks.first_cut = time.perf_counter()
        return await render(text, *a, **k)

    async def null_speak(room: Any, text: str, audio: bytes | None = None, *a: Any, **k: Any) -> dict[str, Any]:
        if marks.first_sound is None and audio:
            marks.first_sound = time.perf_counter()
        marks.spoken.append(text)
        return {"room": room, "text": text, "has_audio": bool(audio), "spoken": True}

    async def null_stop(room: Any = None) -> None:
        await app.bus.publish("speaker.stop", {"room": room})

    stt.transcribe, tts.render = timed_transcribe, timed_render
    speakers.speak, speakers.stop = null_speak, null_stop
    type(speakers).supports_queue = property(lambda self: True)  # the HUD's queue: what a hands-free answer gets


def pct(vals: list[float], p: float) -> float:
    vals = sorted(v for v in vals if not math.isnan(v))
    return round(vals[max(0, math.ceil(len(vals) * p) - 1)]) if vals else float("nan")


async def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--model", default="tactwell-fast")
    ap.add_argument("--clips", default=str(Path(tempfile.gettempdir()) / "tactwell-voice-bench-clips"))
    ap.add_argument("--out", default="")
    ap.add_argument("--only", type=int, default=0, help="first N clips")
    args = ap.parse_args()
    folder = Path(args.clips)
    clips = make_clips(folder)[: args.only or None]
    rows: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="tactwell-bench-") as tmp:
        app = await build_app(Path(tmp), args.model)
        try:
            marks = Marks()
            instrument(app, marks)
            await asyncio.to_thread(app.voice.stt.warm) if hasattr(app.voice.stt, "warm") else None
            warm = getattr(app.brain.local, "warm_on_wake", None)
            if callable(warm):
                await warm()
            await app.voice.handle_text("Hello.", room="office")  # every model loaded before the first timed turn
            for run in range(args.runs):
                for i, clip in enumerate(clips):
                    audio = read_clip(folder / clip["file"])
                    vad = build_vad()
                    utt, eos = end_of_speech(audio, clip["speech_end"], vad)
                    if utt is None:
                        print(f"clip {i}: turn never ended")
                        continue
                    marks.reset()
                    marks.heard = time.perf_counter()
                    result = await app.voice.handle_audio(wav_bytes(utt), room="office", require_wake=False)
                    h = marks.heard
                    row = {"run": run, "clip": i, "said": clip["text"], "heard": result.heard,
                           "reply": result.reply, "by": result.handled_by, "eos_ms": eos,
                           "hearing_ms": round(1000 * (marks.stt_done - h)) if marks.stt_done else None,
                           "thinking_ms": round(1000 * (marks.first_cut - marks.stt_done))
                           if marks.first_cut and marks.stt_done else None,
                           "voice_ms": round(1000 * (marks.first_sound - marks.first_cut))
                           if marks.first_sound and marks.first_cut else None}
                    row["first_sound_ms"] = (round(eos + 1000 * (marks.first_sound - h))
                                             if marks.first_sound else None)
                    rows.append(row)
                    print(f"{i:2d} {row['by']:8s} eos {eos:5.0f} hear {row['hearing_ms']} think {row['thinking_ms']} "
                          f"voice {row['voice_ms']} -> first sound {row['first_sound_ms']} | {result.reply[:60]!r}",
                          flush=True)
                    await asyncio.sleep(1.5)  # out of the follow-up window's duplicate checks
                    app.voice._last_heard = ("", 0.0)
        finally:
            await app.stop()
    table = {}
    for step in ("eos_ms", "hearing_ms", "thinking_ms", "voice_ms", "first_sound_ms"):
        vals = [float(r[step]) for r in rows if isinstance(r.get(step), (int, float))]
        table[step] = {"p50": round(statistics.median(vals)) if vals else None, "p95": pct(vals, 0.95), "n": len(vals)}
    print("step            p50     p95    n")
    for step, v in table.items():
        print(f"{step:14s} {v['p50']!s:>6} {v['p95']!s:>7} {v['n']:>4}")
    if args.out:
        Path(args.out).write_text(json.dumps({"model": args.model, "table": table, "rows": rows}, indent=1),
                                  encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
