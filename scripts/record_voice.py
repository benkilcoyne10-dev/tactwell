"""Record a microphone to a WAV for voice tests (Nov 29: The user offered his own "hey basil" on the desk EMEET).

    .venv\\Scripts\\python.exe scripts\\record_voice.py --seconds 900 --device "Microphone (EMEET"

Writes data/voice_tests/<name>_<time>.wav (16 kHz mono, written as it goes: a run that's stopped early still leaves a
file scripts/analyze_voice.py can read) and a .json beside it with the start time, to line it up with
data/logs/basil.log. Basil's own listener keeps running meanwhile: Windows shares the mic. A file named STOP in
data/voice_tests ends the recording early.
"""
from __future__ import annotations

import argparse
import json
import queue
import time
import wave
from datetime import datetime
from pathlib import Path

import numpy as np
import sounddevice as sd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "voice_tests"


def find_input(name: str) -> int:
    """The mic whose name has ``name`` in it, on MME first (the host API Basil's own listener uses)."""
    devices = sd.query_devices()
    wanted = [i for i, d in enumerate(devices) if d["max_input_channels"] > 0 and name.lower() in d["name"].lower()]
    if not wanted:
        raise SystemExit(f"no microphone named like {name!r}")
    mme = [i for i in wanted if sd.query_hostapis(devices[i]["hostapi"])["name"] == "MME"]
    return (mme or wanted)[0]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seconds", type=float, default=900.0)
    ap.add_argument("--device", default="Microphone (EMEET")
    ap.add_argument("--name", default="owner")
    ap.add_argument("--rate", type=int, default=16000)
    args = ap.parse_args()
    dev = find_input(args.device)
    OUT.mkdir(parents=True, exist_ok=True)
    stop = OUT / "STOP"
    stop.unlink(missing_ok=True)
    started = datetime.now()
    path = OUT / f"{args.name}_{started:%Y%m%d_%H%M%S}.wav"
    meta = {"device": sd.query_devices(dev)["name"], "rate": args.rate, "seconds": args.seconds,
            "started": started.isoformat(timespec="milliseconds"), "started_epoch": time.time()}
    path.with_suffix(".json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    blocks: queue.Queue[np.ndarray] = queue.Queue()

    def heard(indata: np.ndarray, frames: int, t: object, status: object) -> None:
        blocks.put(indata[:, 0].copy())

    print(f"recording {meta['device']} to {path} for {args.seconds:.0f} s", flush=True)
    with wave.open(str(path), "wb") as w, sd.InputStream(device=dev, channels=1, samplerate=args.rate,
                                                        dtype="float32", blocksize=args.rate // 10, callback=heard):
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(args.rate)
        end, loudest, reported = time.monotonic() + args.seconds, 0.0, time.monotonic()
        while time.monotonic() < end and not stop.exists():
            try:
                block = blocks.get(timeout=1.0)
            except queue.Empty:
                continue
            w.writeframes((np.clip(block, -1, 1) * 32767).astype(np.int16).tobytes())
            loudest = max(loudest, float(np.sqrt(np.mean(block ** 2))))
            if time.monotonic() - reported >= 30:
                print(f"{datetime.now():%H:%M:%S} loudest {loudest:.3f}", flush=True)
                loudest, reported = 0.0, time.monotonic()
    stop.unlink(missing_ok=True)
    print(f"done: {path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
