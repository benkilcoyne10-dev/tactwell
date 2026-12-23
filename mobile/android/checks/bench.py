"""How well and how cheaply the Android app's listening works, on a PC: the app's own Java, the real speech model, and
made-up voices (Kokoro) in a quiet and a noisy room. Plays nothing. Needs a JDK, vosk, kokoro_onnx and its voices.

    python mobile/android/checks/bench.py <speech model folder> <kokoro folder> [name as the model writes it]

What it can't tell: a real microphone in a real pocket, and what a real phone's battery makes of it.
"""
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import vosk
from kokoro_onnx import Kokoro

RATE = 16000
HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "app" / "src" / "main" / "java" / "app" / "tactwell"
VOICES = ["af_heart", "af_bella", "af_nicole", "am_michael", "am_fenrir", "am_puck", "bf_emma", "bm_george"]
ASKS = ["Hey {n}, what's on my calendar today?", "Okay {n}, turn off the kitchen lights.", "Hey {n}. How did I sleep?"]
NEAR = ["That went well, thanks.", "Hey, that's well done.", "Hey Matt, well, I think so.", "Okay, that will do.",
        "Hey, Max will call you later.", "They acted well in the play.", "Hey, is the attic well lit?", "Okay, tell them well done."]
QUIET, FAN = 25, 250          # room noise, 16-bit level
CLOSE, ROOM = 2500, 700       # a voice near the phone, and across a room


def main() -> None:
    model_dir, kokoro_dir = sys.argv[1], Path(sys.argv[2])
    name = sys.argv[3] if len(sys.argv) > 3 else "tact well"
    vosk.SetLogLevel(-1)
    model = vosk.Model(model_dir)
    grammar = json.dumps([f"hey {name}", f"okay {name}", "[unk]"])
    tts = Kokoro(str(kokoro_dir / "kokoro-v1.0.onnx"), str(next(kokoro_dir.glob("voices*.bin"))))
    rng = np.random.default_rng(7)
    java = shutil.which("java", path=str(Path(os.environ["JAVA_HOME"]) / "bin"))
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([java.replace("java.", "javac.") if java.endswith(".EXE") or java.endswith(".exe") else java + "c", "-d", tmp,
                        *(str(SRC / f"{n}.java") for n in ("Gate", "Words", "Rules", "Ear")), str(HERE / "Bench.java")], check=True)
        app = subprocess.Popen([java, "-cp", tmp, "app.tactwell.Bench", name], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        spent = [0.0]

        def listen(pcm: np.ndarray) -> dict:
            app.stdin.write(struct.pack(">i", len(pcm)) + pcm.astype("<i2").tobytes())
            app.stdin.flush()
            rec = vosk.KaldiRecognizer(model, RATE, grammar)
            while True:
                what = app.stdout.read(1)
                if what == b"d":
                    wakes, sent, samples, gate = struct.unpack(">iiqq", app.stdout.read(24))
                    return {"wakes": wakes, "sent": sent, "model_s": samples / RATE, "gate_ms": gate / 1e6}
                raw = app.stdout.read(struct.unpack(">i", app.stdout.read(4))[0] * 2)
                t = time.process_time()
                if what == b"r":
                    rec.Reset()
                    continue
                done = rec.AcceptWaveform(raw)
                text = json.loads(rec.Result())["text"] if done else json.loads(rec.PartialResult())["partial"]
                spent[0] += time.process_time() - t
                answer = text.encode()
                app.stdin.write(struct.pack(">H", len(answer)) + answer)
                app.stdin.flush()

        def say(text: str, voice: str) -> np.ndarray:
            sound, rate = tts.create(text, voice=voice, speed=1.0, lang="en-us")
            at = np.arange(0, len(sound), rate / RATE)
            return np.interp(at, np.arange(len(sound)), sound)

        def room(voice: np.ndarray, level: float, noise: float, before: float = 3, after: float = 5) -> np.ndarray:
            loud = np.sqrt(np.mean(voice[np.abs(voice) > 0.01] ** 2))
            pcm = np.concatenate([np.zeros(int(before * RATE)), voice / loud * level, np.zeros(int(after * RATE))])
            return np.clip(pcm + rng.normal(0, noise, len(pcm)), -32768, 32767)

        asks = [(say(a.format(n=name), v), v, a) for v in VOICES for a in ASKS]
        for label, level, noise in (("near, quiet", CLOSE, QUIET), ("across the room", ROOM, QUIET), ("near, with a fan", CLOSE, FAN),
                                    ("across the room, with a fan", ROOM, FAN)):
            got = [listen(room(s, level, noise))["wakes"] for s, _, _ in asks]
            missed = [f"{v}: {a}" for (_, v, a), g in zip(asks, got) if not g]
            print(f"{label}: heard {len(asks) - len(missed)} of {len(asks)}" + (f"; missed {missed[:3]}" if missed else ""), flush=True)
        near = [(t, v) for v in VOICES for t in NEAR]
        wrong = [f"{v}: {t}" for t, v in near if listen(room(say(t, v), CLOSE, QUIET))["wakes"]]
        print(f"near misses: woke for {len(wrong)} of {len(near)} {wrong[:4]}", flush=True)

        doc = re.sub(r"[`*#|\[\]()<>_]|https?://\S+", " ", (HERE.parents[2] / "docs/PRIVACY.md").read_text(encoding="utf-8"))
        lines = [s.strip() for s in re.split(r"(?<=[.:])\s+", doc) if 40 < len(s.strip()) < 300][:60]
        talk = np.concatenate([room(say(s, VOICES[i % len(VOICES)]), ROOM, QUIET, 0, 0.6) for i, s in enumerate(lines)])
        spent[0] = 0
        r = listen(talk)
        minutes = len(talk) / RATE / 60
        print(f"{minutes:.1f} minutes of talk, a television say: woke {r['wakes']} times, model ran {r['model_s'] / 60 / minutes:.0%} of it, "
              f"{spent[0] / minutes:.2f} s of processor a minute on this PC", flush=True)
        r = listen(rng.normal(0, QUIET, RATE * 1800))
        print(f"30 minutes of a quiet room: model ran {r['model_s']:.0f} s, first stage {r['gate_ms'] / 30:.2f} ms of processor a minute on this PC")
        fan = rng.normal(0, FAN, RATE * 600)
        print(f"10 minutes of a fan: model ran {listen(fan)['model_s']:.0f} s")
        app.stdin.write(struct.pack(">i", -1))
        app.stdin.close()


if __name__ == "__main__":
    main()
