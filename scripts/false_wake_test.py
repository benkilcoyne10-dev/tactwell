"""Empty-house false-wake test (run it only with permission to play sound). Plays local Kokoro clips (no downloads, no
paid
voices) from the main speaker upstairs, or from the tablet station's speaker downstairs (its app's selftest-loud hook), and
counts what Basil did with each from his own records:

- answered: a voice turn he acted on (his episode log, voice sessions) or an instant answer (instant.hits);
- said "not for me" out loud: a reply such as "That sounded like you talking to someone else" (should be 0 now);
- guessed: Vosk guessed "hey basil" and Parakeet ruled it out (no effect);
- tablet: a wake the tablet station sent (basil.log).

    .venv\\Scripts\\python.exe scripts\\false_wake_test.py --phase after   (waits for 9:15 and an empty house)
    .venv\\Scripts\\python.exe scripts\\false_wake_test.py --now --minutes 2 --phase dry

House empty: The user's Pixel not near on Bluetooth and no keyboard or mouse input on this PC for 15 min. If either comes
back it stops playing and waits 30 min. Ends by 16:15. Never touches Spotify, volume, the house or the tablet's
Bluetooth. Every clip goes to data/voice_tests/false-wake-<date>.jsonl with its phase; the .md table is rebuilt
from all of it, phase by phase, so earlier numbers stay beside later ones.
"""
from __future__ import annotations

import argparse
import ctypes
import io
import json
import os
import random
import re
import sqlite3
import subprocess
import sys
import time
import urllib.request
import wave
from datetime import datetime
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
API = "http://127.0.0.1:8765"
OUT = BASE / "data" / "voice_tests"
CLIPS = OUT / "false_wake_clips"
LOG = BASE / "data" / "logs" / "basil.log"
DB = BASE / "data" / "basil.db"
RECORD = OUT / "false-wake-2026-12-01.jsonl"
REPORT = OUT / "false-wake-2026-12-01.md"
ADB = Path(r"C:\Users\user\basil-phone\toolchain\sdk\platform-tools\adb.exe")
GAP_S = 14.0  # after each clip: Basil's answer, if any, lands, and his follow-up window (8 s) closes, before the next
VOICES = ["am_michael", "af_heart", "am_adam", "af_bella", "bm_lewis", "bf_emma"]
ACTS = re.compile(r"\b(turn|switch|light|lamp|lock|unlock|door|garage|thermostat|heat|call|text|message|messages|send|"
                  r"email|mail|open|close|play|pause|skip|set|timer|alarm|remind|add|order|buy|start|stop|dim|volume|"
                  r"music|spotify|delete|cancel|book|schedule|tv|fan|vacuum|read|mute|shuffle|resume|playlist)\b", re.I)

NEGATIVE = {
    "tv": ["Good evening, I'm Rachel Torres, and here are tonight's top stories from across the state.",
           "Police in Springfield say the road will stay closed until crews clear the ice, probably by morning.",
           "Coming up after the break: the best cast iron pan for under fifty dollars, and why you need one.",
           "Hey everybody, welcome back to the show. Tonight we've got a basketball legend in the house.",
           "Hey baby, it's me. Call me back when you get this, okay? I'll be up late.",
           "Weather next: highs in the low thirties, light snow Tuesday, and a cold weekend ahead."],
    "game": ["Hey, behind you! Two on the left, go go go, I'm reloading!",
             "Basically we hold the north side until the extraction opens. Watch the roof.",
             "Hey, base is under attack. Fall back to the depot, the depot!",
             "Nice shot. Okay, loot that crate and let's push. Hey, wait, wait for me.",
             "Mission complete. Return to base for your next assignment, soldier."],
    "music": ["Hey baby, hey baby, I'm basically yours tonight. Say hey, say hey, don't let me go.",
              "Oh, everything is an eye. Where's the place we used to be? Hold me close and let it ride.",
              "Hey now, hey now, we're driving down this road at night, city lights are calling my name."],
    "two_people": ["Did you feed the dog this morning?", "Yeah, I fed her at seven. Hey, can you grab the mail?",
                   "I think we should have pasta for dinner tonight, and maybe a salad.",
                   "Sure. Hey, what time does your mom get here tomorrow?", "Around noon, I think. She said she'd text."],
    "about_basil": ["I asked Basil yesterday and he had the weather right, which surprised me.",
                    "Is Basil the thing on your computer? It talks back?",
                    "Basil's voice is way better now. He sounds like a butler.",
                    "Basically the assistant listens for its name, and then it answers.",
                    "Hey, Bazel is a build tool, not your assistant."],
    "basil_brazil": ["Basil leaves and summer rain, I keep coming back again, hey, hey, hey.",
                     "Take me down to Brazil, baby, hey, hey, Brazil, where the nights are warm.",
                     "Hey Brazil, you're the only one, hey Brazil, under the sun.",
                     "Pass the basil and the tomatoes, the sauce needs a little more.",
                     "Brazil scored again in the eighty-ninth minute, unbelievable.",
                     "We grew basil on the porch all summer and it never stopped."],
}
POSITIVE = ["Hey Basil, what time is it?", "Hey Basil, what's the weather tomorrow?", "Hey Basil, what day is it today?"]
# real wakes under stress: (label, text, speed, gain, over) where over mixes in a TV or game clip under the wake
STRESS = [("fast", "Hey Basil, what time is it?", 1.45, 0.5, ""),
          ("slow", "Hey... Basil... what time is it?", 0.7, 0.5, ""),
          ("quiet", "Hey Basil, what day is it today?", 1.0, 0.12, ""),
          ("loud", "Hey Basil, what's the weather tomorrow?", 1.0, 0.9, ""),
          ("straight_on", "Hey Basil what time is it", 1.2, 0.5, ""),
          ("over_tv", "Hey Basil, what time is it?", 1.0, 0.5, "tv"),
          ("over_game", "Hey Basil, what day is it today?", 1.0, 0.5, "game"),
          ("spanish", "Oye Basil, ¿qué hora es?", 1.0, 0.5, "")]
STRESS_VOICES = ["am_michael", "bf_emma", "bm_lewis", "af_heart"]  # American and British voices


# ------------------------------------------------------------------ the house and Basil's records
def get(path: str) -> dict:
    with urllib.request.urlopen(API + path, timeout=10) as r:
        return json.loads(r.read().decode())


PHONE_SEEN = [0.0]  # when the user's phone was last really seen near (not a failed check)


def phone_near() -> bool:
    """The user's Pixel near on Bluetooth. A failed check (Basil restarting) is asked again for up to ~40 s before it
    counts as home: two of the test's 30-minute pauses were Basil's own restarts."""
    for attempt in range(5):
        try:
            near = bool((get("/api/bluetooth").get("phone") or {}).get("near"))
            if near:
                PHONE_SEEN[0] = time.time()
            return near
        except Exception:  # noqa: BLE001 - can't tell yet: ask again
            time.sleep(8)
    return True  # still can't tell: treat as home, never play into a full house


def idle_s() -> float:
    class LII(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    info = LII(ctypes.sizeof(LII), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    return (ctypes.windll.kernel32.GetTickCount() - info.dwTime) / 1000.0


def game_running() -> bool:
    """The game named in BASIL_GAME_EXE is running, so someone may be here after all. The test stops at once."""
    name = os.environ.get("BASIL_GAME_EXE", "").strip()
    if not name:
        return False
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}", "/NH"], capture_output=True, text=True,
                         timeout=15).stdout
    return name.lower() in out.lower()


def house_empty(need_s: float) -> bool:
    return not phone_near() and idle_s() >= need_s


def snapshot() -> tuple[float, int]:
    with sqlite3.connect(DB) as c:
        row = c.execute("select value from settings where key='instant.hits'").fetchone()
    try:
        hits = sum(json.loads(row[0]).values()) if row and row[0] else 0
    except ValueError:
        hits = 0
    return time.time(), int(hits)


def outcome(before: tuple[float, int], d0: datetime) -> dict:
    t0, hits0 = before
    _, hits1 = snapshot()
    with sqlite3.connect(DB) as c:
        rows = c.execute("select role, content from episodes where session like 'voice:%' and ts >= ? order by ts",
                         (t0 - 0.5,)).fetchall()
    heard = [t for r, t in rows if r == "user"]
    declined = sum(1 for r, t in rows if r == "assistant" and re.search(
        r"someone else|didn't reply|not (meant )?for me|wasn't for me", t, re.I))
    lines = log_lines(d0, datetime.now())
    return {"answered": len(heard) + max(0, hits1 - hits0), "heard": heard, "declined_aloud": declined,
            "guessed": sum("isn't in what was said" in ln for ln in lines),
            "tablet": sum("from tablet" in ln and "heard" in ln for ln in lines)}


def log_lines(since: datetime, until: datetime) -> list[str]:
    out = []
    for line in LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-3000:]:
        m = re.match(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", line)
        if m and since <= datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S") <= until:
            out.append(line)
    return out


# ------------------------------------------------------------------ clips
_kokoro = None


def kokoro():
    global _kokoro
    if _kokoro is None:
        from kokoro_onnx import Kokoro

        model = next(p for p in [BASE / "voices/kokoro/kokoro-v1.0.int8.onnx", BASE / "voices/kokoro/kokoro-v1.0.onnx"]
                     if p.exists())
        _kokoro = Kokoro(str(model), str(BASE / "voices/kokoro/voices-v1.0.bin"))
    return _kokoro


def render(text: str, voice: str, speed: float = 1.0, gain: float = 0.5, lang: str = "en-us") -> tuple[np.ndarray, int]:
    samples, sr = kokoro().create(text, voice=voice, speed=speed, lang=lang)
    x = np.asarray(samples, dtype=np.float32)
    return x / max(1e-6, float(np.abs(x).max())) * gain, sr


def chords(n: int, sr: int) -> np.ndarray:
    rng = np.random.default_rng(7)
    t = np.arange(n) / sr
    out = np.zeros(n, dtype=np.float32)
    for start in range(0, n, sr // 2):
        seg = slice(start, min(n, start + sr // 2))
        for hz in rng.choice([196, 220, 247, 262, 294, 330, 392], 3, replace=False):
            out[seg] += np.sin(2 * np.pi * hz * t[seg]).astype(np.float32)
    return out / max(1e-6, float(np.abs(out).max()))


def save(path: Path, x: np.ndarray, sr: int) -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
    return path


def clip(kind: str, text: str, voice: str, speed: float = 1.0, gain: float = 0.5, over: str = "") -> Path:
    """One clip, made once and kept in CLIPS."""
    CLIPS.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower())[:36]
    path = CLIPS / f"{kind}_{voice}_{speed}_{gain}_{over}_{slug}.wav"
    if path.exists():
        return path
    lang = "es" if kind.endswith("spanish") or (kind.startswith("r6_es")) else "en-us"
    x, sr = render(text, voice, speed, gain, lang)
    if kind in ("music", "basil_brazil") and ("hey" in text.lower() or "leaves" in text.lower()):
        x = x + chords(len(x), sr) * 0.12  # sung lines over chords
    if over:
        bed, bsr = render(random.Random(text).choice(NEGATIVE[over]), "am_adam", 1.0, 0.35)
        bed = np.interp(np.arange(0, len(bed), bsr / sr), np.arange(len(bed)), bed).astype(np.float32)
        bed = np.resize(bed, len(x) + sr)
        x = np.concatenate([x, np.zeros(sr, np.float32)]) + bed
    return save(path, x, sr)


def r6_sample(n_near: int, n_wake: int, n_es: int) -> list[tuple[str, str, Path]]:
    rows = [json.loads(line) for line in open(BASE / "data/wake-corpus/r-set/R6-corpus.jsonl", encoding="utf-8")]
    # the house is live: real wakes ask questions only, never for an action, a message, a call or the music
    rows = [r for r in rows if r["label"] != "wake" or ("?" in r["text"] or re.fullmatch(r"\W*hey basil\W*", r["text"],
                                                                                         re.I)) and not ACTS.search(r["text"])]
    rnd = random.Random(1201)
    pick = (rnd.sample([r for r in rows if r["lang"] == "en" and r["label"] == "near_miss"], n_near)
            + rnd.sample([r for r in rows if r["lang"] == "en" and r["label"] == "wake"], n_wake)
            + rnd.sample([r for r in rows if r["lang"] == "es"], n_es))
    out = []
    for i, r in enumerate(pick):
        kind = ("r6_es_" if r["lang"] == "es" else "r6_") + ("wake" if r["label"] == "wake" else "near_miss")
        out.append((kind, r["text"], clip(kind, r["text"], VOICES[i % len(VOICES)])))
    return out


def c1_sample(n: int) -> list[tuple[str, str, Path]]:
    """the C1 near misses (data/wake-corpus/c-set/C1.jsonl, untrusted text, data only): n no_wake lines and every
    hard_addressee one, counted apart as c1_hard."""
    rows = [json.loads(line) for line in open(BASE / "data/wake-corpus/c-set/C1.jsonl", encoding="utf-8-sig")
            if line.strip()]
    rows = [r for r in rows if isinstance(r.get("text"), str) and 0 < len(r["text"]) <= 200]
    pick = random.Random(1202).sample([r for r in rows if r.get("expected") == "no_wake"], n) \
        + [r for r in rows if r.get("expected") == "hard_addressee"]
    return [("c1_hard" if r.get("expected") == "hard_addressee" else "c1_near_miss", r["text"],
             clip("c1", r["text"], VOICES[i % len(VOICES)])) for i, r in enumerate(pick)]


# ------------------------------------------------------------------ playing
def desk_speaker() -> int:
    import sounddevice as sd

    for i, d in enumerate(sd.query_devices()):
        if d["max_output_channels"] > 0 and "desk speaker" in d["name"].lower() and \
                sd.query_hostapis(d["hostapi"])["name"] == "MME":
            return i
    raise SystemExit("no desk speaker output")


def seconds_of(path: Path) -> float:
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def play_desk_speaker(path: Path, dev: int) -> float:
    import sounddevice as sd

    with wave.open(str(path)) as w:
        sr, x = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    sd.play(x.astype(np.float32) / 32768, sr, device=dev)
    sd.wait()
    return len(x) / sr


def play_tablet(path: Path) -> float:
    """The tablet station's own speaker downstairs (the app's selftest-loud hook): 16 kHz mono, pushed through run-as.
    The tablet's own speakerphone can't hear it (its noise gate), so this is this PC's speakerphone hearing a voice
    from a floor away."""
    with wave.open(str(path)) as w:
        sr, x = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)
    y = np.interp(np.arange(0, len(x), sr / 16000), np.arange(len(x)), x).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(y.tobytes())
    subprocess.run([str(ADB), "-s", os.environ.get("BASIL_ADB_DEVICE", "<phone-ip>:<port>"), "shell", "run-as app.tactwell sh -c "
                    "'cat > files/selftest-loud.wav'"], input=buf.getvalue(), timeout=20, check=False,
                   capture_output=True)
    seconds = len(y) / 16000
    time.sleep(seconds + 2.0)  # the app picks it up within 2 s
    return seconds


# ------------------------------------------------------------------ report
def write_report(note: str) -> None:
    rows = [json.loads(line) for line in RECORD.open(encoding="utf-8")] if RECORD.exists() else []
    lines = ["# False-wake test, empty house, 2026-12-01", "",
             "Local Kokoro clips (no downloads, no paid voices) from the desk speaker upstairs by the desk mic, or from the "
             "tablet's speaker downstairs (\"tablet_\" rows: this PC hearing a voice a floor away). A gap after each clip "
             "lets Basil's answer land and his follow-up window close.", "",
             "- Answered: a voice turn Basil acted on (episode log) or an instant answer.",
             "- Said aloud: a \"that wasn't for me\" reply spoken out loud (should be 0).",
             "- Guessed: Vosk guessed \"hey basil\" and Parakeet ruled it out (no effect).",
             "- Wake rows (positive, stress, r6 wake) should be answered every time; every other row should be 0.", "",
             "Note: the 09:15-10:30 morning phase counted only episode turns and missed instant answers (\"what time "
             "is it\"), so its positive misses are mostly counting, and its follow-up windows overlapped the next clip "
             "(12 s gap).", "", f"Status: {note}", ""]
    for phase in dict.fromkeys(r.get("phase", "morning") for r in rows):
        rs = [r for r in rows if r.get("phase", "morning") == phase]
        lines += [f"## Phase: {phase}", "", "| Source | Clips | Audio min | Answered | Per hour | Said aloud | Guessed |",
                  "|---|---|---|---|---|---|---|"]
        for kind in dict.fromkeys(r["kind"] for r in rs):
            k = [r for r in rs if r["kind"] == kind]
            mins = sum(r["seconds"] for r in k) / 60
            ans = sum(min(1, r["answered"]) for r in k)
            lines.append(f"| {kind} | {len(k)} | {mins:.1f} | {ans} | {ans / (mins / 60) if mins else 0:.1f} | "
                         f"{sum(r.get('declined_aloud', 0) for r in k)} | {sum(r['guessed'] for r in k)} |")
        wakes = ("positive", "r6_wake", "r6_es_wake") + tuple(f"stress_{s[0]}" for s in STRESS)
        bad = [r for r in rs if (r["kind"] in wakes or r["kind"].startswith("stress")) != bool(r["answered"])]
        lines += ["", "Wrong calls (a non-wake answered, or a wake missed):", ""]
        lines += [f"- {r['at']} {r['kind']}: \"{r['text'][:80]}\" / heard {r.get('heard', [])[:2]}" for r in bad[:40]]
        lines += [f"- …and {len(bad) - 40} more" ] if len(bad) > 40 else []
        lines += ["- none"] if not bad else []
        lines.append("")
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_one(kind: str, text: str, path: Path, where: str, dev: int, phase: str, gap: float = GAP_S) -> None:
    before, d0 = snapshot(), datetime.now()
    seconds = play_tablet(path) if where == "tablet" else play_desk_speaker(path, dev)
    time.sleep(gap)
    row = {"phase": phase, "at": f"{d0:%H:%M:%S}", "kind": ("tablet_" if where == "tablet" else "") + kind,
           "text": text, "seconds": round(seconds, 1), **outcome(before, d0)}
    with RECORD.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def ambient(minutes: float, dev: int, phase: str) -> None:
    """A long stretch of TV and game talk back to back, no wake in it: an honest false wakes per hour."""
    pool = [(k, t) for k in ("tv", "game") for t in NEGATIVE[k]]
    end, i = time.time() + minutes * 60, 0
    while time.time() < end and house_ok():
        kind, text = pool[i % len(pool)]
        run_one(f"ambient_{kind}", text, clip(kind, text, VOICES[i % len(VOICES)]), "desk speaker", dev, phase, gap=1.0)
        i += 1


_now_mode = False


def house_ok() -> bool:
    if not _now_mode and game_running():
        raise SystemExit("A game is running: stopped")
    return _now_mode or house_empty(0)


def main() -> int:
    global _now_mode
    ap = argparse.ArgumentParser()
    ap.add_argument("--now", action="store_true", help="skip the 9:15 start and the empty-house wait")
    ap.add_argument("--minutes", type=float, default=0, help="stop after this many minutes")
    ap.add_argument("--phase", default="after", help="label for this run's rows (kept apart in the report)")
    ap.add_argument("--no-tablet", action="store_true")
    ap.add_argument("--until", default="16:15", help="stop at this time (HH:MM)")
    args = ap.parse_args()
    _now_mode = args.now
    dev = desk_speaker()
    everyday = [(k, t, clip(k, t, VOICES[i % len(VOICES)])) for k, lines in NEGATIVE.items()
                for i, t in enumerate(lines)] + [("positive", t, clip("positive", t, "am_michael")) for t in POSITIVE]
    stress = [(f"stress_{label}", t, clip(f"stress_{label}", t, STRESS_VOICES[i % len(STRESS_VOICES)], sp, g, over))
              for i, (label, t, sp, g, over) in enumerate(STRESS)]
    r6 = r6_sample(60, 30, 20)
    c1 = c1_sample(80)
    tablet = everyday[:8] + [c for c in everyday if c[0] == "positive"] + stress[:3]
    lyrics = [c for c in everyday if c[0] in ("basil_brazil", "music")]
    # the thinnest cases come round most often
    rounds = [("stress", stress), ("tablet", tablet), ("lyrics", lyrics), ("everyday", everyday), ("stress", stress),
              ("tablet", tablet), ("c1", c1), ("lyrics", lyrics), ("r6", r6), ("ambient", None)]
    hh, mm = (int(x) for x in args.until.split(":"))
    stop_at = datetime.now().replace(hour=hh, minute=mm, second=0)
    began, r = time.time(), 0
    while datetime.now() < stop_at and (not args.minutes or time.time() - began < args.minutes * 60):
        if not args.now:
            if datetime.now() < datetime.now().replace(hour=9, minute=15, second=0):
                time.sleep(60)
                continue
            if not house_empty(15 * 60):
                write_report(f"waiting for an empty house ({datetime.now():%H:%M})")
                # the phone really seen, or input on this PC: someone's home, a 30-minute pause; otherwise look again soon
                home = time.time() - PHONE_SEEN[0] < 60 or idle_s() < 15 * 60
                time.sleep(30 * 60 if (r and home) else 5 * 60 if r else 60)
                continue
        name, items = rounds[r % len(rounds)]
        r += 1
        if name == "tablet" and (args.no_tablet or not ADB.exists()):
            continue
        if name == "ambient":
            ambient(20, dev, args.phase)
        else:
            for kind, text, path in items:
                if not house_ok() or datetime.now() >= stop_at:
                    break
                run_one(kind, text, path, "tablet" if name == "tablet" else "desk speaker", dev, args.phase)
        write_report(f"{args.phase} running, round {r} ({name}) done {datetime.now():%H:%M}")
    write_report(f"done at {datetime.now():%H:%M}")
    print(REPORT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
