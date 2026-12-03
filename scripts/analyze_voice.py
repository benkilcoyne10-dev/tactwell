"""What Basil's ears make of a recording from scripts/record_voice.py: each stretch of sound, when it was, how loud,
whether the Vosk wake gate fired on it (and finished the phrase), what Parakeet heard, and what Basil's log says he did
with it at the time.

    .venv\\Scripts\\python.exe scripts\\analyze_voice.py data\\voice_tests\\owner_20261129_141500.wav [--clips]

``--clips`` also saves each stretch as its own WAV beside the recording (for replay tests through a speaker). The
results go to a .segments.json beside the recording too.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
import wave
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LOG = ROOT / "data" / "logs" / "basil.log"
WAKE_MODEL = ROOT / "models" / "vosk-small-en-us"
_STAMP = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),(\d{3}) ")


def read_pcm(path: Path) -> tuple[np.ndarray, int]:
    """Samples from the data chunk to the end of the file: a recording stopped early has a header that undercounts."""
    raw = path.read_bytes()
    with wave.open(io.BytesIO(raw[:44] + b"\0\0")) as w:
        rate = w.getframerate()
    at = raw.find(b"data")
    data = raw[at + 8:] if at >= 0 else raw[44:]
    return np.frombuffer(data[: len(data) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768.0, rate


def stretches(x: np.ndarray, rate: int, frame_s: float = 0.03, gap_s: float = 0.6, pad_s: float = 0.3,
              min_s: float = 0.4) -> list[tuple[float, float, float]]:
    """(start s, end s, level) for each stretch of sound well over the room's floor."""
    n = int(rate * frame_s)
    frames = x[: len(x) // n * n].reshape(-1, n)
    rms = np.sqrt((frames ** 2).mean(axis=1))
    floor = float(np.percentile(rms, 20)) if rms.size else 0.0
    on = rms > max(0.008, floor * 3)
    out: list[list[float]] = []
    for i in np.flatnonzero(on):
        t = i * frame_s
        if out and t - out[-1][1] <= gap_s:
            out[-1][1] = t + frame_s
        else:
            out.append([t, t + frame_s])
    total = len(x) / rate
    result = []
    for start, end in out:
        if end - start < min_s:
            continue
        a, b = max(0.0, start - pad_s), min(total, end + pad_s)
        seg = x[int(a * rate):int(b * rate)]
        result.append((a, b, float(np.sqrt(np.mean(seg ** 2)))))
    return result


def wav_bytes(samples: np.ndarray, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes())
    return buf.getvalue()


_VOSK: list[object] = []


def vosk_says(samples: np.ndarray, rate: int) -> str:
    """"sure" (Vosk finished "hey basil"), "guess" (fired mid-phrase) or "" on this stretch alone."""
    from basil.voice.turns import VoskWakeGate

    if not _VOSK:
        from vosk import Model, SetLogLevel  # type: ignore[import-not-found]

        SetLogLevel(-1)
        _VOSK.append(Model(str(WAKE_MODEL)))
    from vosk import KaldiRecognizer  # type: ignore[import-not-found]

    gate = VoskWakeGate(WAKE_MODEL, recognizer=KaldiRecognizer(_VOSK[0], 16000, VoskWakeGate.GRAMMAR))
    quiet = np.zeros(rate // 2, np.float32)
    fired = False
    for chunk in np.array_split(np.concatenate([quiet, samples, quiet, quiet]), max(1, (len(samples) + 2 * rate) // 1600)):
        fired = gate.feed(chunk) or fired
    return "sure" if gate.confirmed() else ("guess" if fired else "")


def log_lines(start: datetime, end: datetime) -> list[str]:
    """Basil's own voice lines (pc mic / voice / spotify) logged between ``start`` and ``end``."""
    if not LOG.exists():
        return []
    out = []
    with LOG.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            m = _STAMP.match(line)
            if not m:
                continue
            at = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S") + timedelta(milliseconds=int(m.group(2)))
            if start <= at <= end and re.search(r"pc mic:|voice:|spotify|barge|interrupt", line):
                out.append(line.rstrip()[11:23] + " " + line.rstrip().split(": ", 1)[-1][:150])
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("wav", type=Path)
    ap.add_argument("--clips", action="store_true")
    ap.add_argument("--threads", type=int, default=3, help="Parakeet's threads (Basil keeps the rest)")
    ap.add_argument("--start", help="only stretches from this wall-clock time (HH:MM:SS)")
    ap.add_argument("--end", help="...up to this one")
    ap.add_argument("--raw", action="store_true", help="also show Parakeet on the whole stretch, without Silero's cut")
    args = ap.parse_args()
    samples, rate = read_pcm(args.wav)
    meta_path = args.wav.with_suffix(".json")
    started = None
    if meta_path.exists():
        started = datetime.fromisoformat(json.loads(meta_path.read_text(encoding="utf-8"))["started"])
    from basil.voice import stt as stt_mod

    stt_mod.PARAKEET_THREADS = args.threads
    ears = stt_mod.ParakeetSTT()
    found = []
    print(f"{args.wav.name}: {len(samples) / rate:.0f} s at {rate} Hz")
    for i, (a, b, level) in enumerate(stretches(samples, rate)):
        when = (started + timedelta(seconds=a)) if started else None
        if when and args.start and when.strftime("%H:%M:%S") < args.start:
            continue
        if when and args.end and when.strftime("%H:%M:%S") > args.end:
            continue
        seg = samples[int(a * rate):int(b * rate)]
        clip = wav_bytes(seg, rate)
        heard = ears._transcribe(clip)
        wake = vosk_says(seg, rate)
        stamp = when.strftime("%H:%M:%S") if when else f"{a:7.1f}s"
        print(f"\n{stamp}  {b - a:4.1f} s  level {level:.3f}  vosk {wake or '-':5}  {heard!r}")
        if args.raw:
            raw = stt_mod.names_spelled(stt_mod.basil_spelled(str(ears.model.recognize(seg, sample_rate=rate)).strip()))
            voiced = ears._voiced(seg)
            print(f"      without Silero: {raw!r}   (Silero kept {voiced.size / rate:.1f} of {seg.size / rate:.1f} s)")
        lines = log_lines(when - timedelta(seconds=0.5), when + timedelta(seconds=b - a + 8)) if when else []
        for line in lines:
            print("      basil " + line)
        item = {"start_s": round(a, 2), "end_s": round(b, 2), "level": round(level, 4), "vosk": wake,
                "parakeet": heard, "at": when.isoformat(timespec="milliseconds") if when else None, "basil": lines}
        if args.clips:
            clip_path = args.wav.with_name(f"{args.wav.stem}_{i:02d}.wav")
            clip_path.write_bytes(clip)
            item["clip"] = clip_path.name
        found.append(item)
    out = args.wav.with_suffix(".segments.json")
    out.write_text(json.dumps(found, indent=2), encoding="utf-8")
    print(f"\n{len(found)} stretches; saved {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
