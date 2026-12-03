"""Out-loud desk test: a stand-in voice says things to Basil from a real speaker, the desk mic hears the room, and
what Basil made of each one is read from his log and his stored turns. For an empty house (the user, Nov 29: "go crazy
with audio tests while im gone"): it talks, and Basil answers, out loud.

    .venv\\Scripts\\python.exe scripts\\desk_loud_test.py --out data\\voice_tests\\loud --label music
    .venv\\Scripts\\python.exe scripts\\desk_loud_test.py --only wake_time_loud,room_talk --speaker "Speakers (Senary"

The stand-in is Kokoro's am_michael (never Basil's own voice). Questions are harmless ones. Nothing here restarts
Basil or changes any setting of his or of Windows.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
LOG = ROOT / "data" / "logs" / "basil.log"
DB = ROOT / "data" / "basil.db"

# name, [(seconds to wait first, words, loudness)], what should happen
CASES: list[tuple[str, list[tuple[float, str, float]], str]] = [
    ("wake_time_loud", [(0, "Hey Basil, what time is it?", 1.0)], "answer"),
    ("wake_time_normal", [(0, "Hey Basil, what time is it?", 0.5)], "answer"),
    ("wake_time_quiet", [(0, "Hey Basil, what time is it?", 0.2)], "answer"),
    ("wake_weather", [(0, "Hey Basil, what's the weather like outside right now?", 0.6)], "answer"),
    ("bare_wake_then_ask", [(0, "Hey Basil.", 0.6), (5.0, "What day of the week is Christmas this year?", 0.6)], "answer"),
    ("joke", [(0, "Hey Basil, tell me a short joke about moving house.", 0.6)], "answer"),
    ("room_talk", [(0, "I think we should have pasta for dinner tonight, and maybe a salad.", 0.6)], "ignore"),
    ("near_miss", [(0, "Hey Bailey, did you feed the dog this morning?", 0.6)], "ignore"),
    ("talk_over", [(0, "Hey Basil, explain in four sentences why the sky is blue.", 0.6), (9.0, "Hey Basil, stop.", 0.8)],
     "stop"),
    ("spanish", [(0, "Oye Basil, ¿qué hora es?", 0.6)], "answer"),
    ("bare_wake_3s_then_ask", [(0, "Hey Basil.", 0.6), (3.0, "What's the capital of France?", 0.6)], "answer"),
    ("long_story_stop", [(0, "Hey Basil, tell me a long story about a lighthouse keeper.", 0.6), (8.0, "Hey Basil, stop.", 0.8)],
     "stop"),
    ("one_breath_normal", [(0, "Hey Basil, what's the temperature outside?", 0.5)], "answer"),
    ("room_talk_in_window", [(0, "Hey Basil, what's two plus two?", 0.6),
                             (9.0, "I think we should have pasta for dinner tonight, and maybe a salad.", 0.6)], "one"),
    ("room_talk_cold", [(0, "I think we should have pasta for dinner tonight, and maybe a salad.", 0.6)], "ignore"),
    ("timer", [(0, "Hey Basil, set a timer for one minute.", 0.6)], "answer"),
    ("wake_date_math", [(0, "Hey Basil, how many days until New Year's Day?", 0.6)], "answer"),
]


def clip(tts: object, text: str, voice: str) -> tuple[np.ndarray, int]:
    samples, rate = tts.create(text, voice=voice, speed=1.0, lang="es" if "¿" in text else "en-us")  # type: ignore[attr-defined]
    x = np.asarray(samples, dtype=np.float32)
    return x / max(1e-6, float(np.abs(x).max())), int(rate)


def play(sd: object, device: int, x: np.ndarray, rate: int, out_rate: int, gain: float) -> None:
    n = int(len(x) * out_rate / rate)
    y = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32) * gain * 0.8
    sd.play(np.column_stack([y, y]), out_rate, device=device, blocking=True)  # type: ignore[attr-defined]


def log_since(offset: int) -> list[str]:
    with LOG.open("rb") as f:
        f.seek(offset)
        return f.read().decode("utf-8", errors="replace").splitlines()


def stamp(line: str) -> float | None:
    m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),(\d{3})", line)
    return dt.datetime.fromisoformat(m.group(1)).timestamp() + int(m.group(2)) / 1000 if m else None


def turns_since(row_id: int) -> list[tuple[str, str]]:
    con = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    rows = con.execute("select role, content from episodes where id > ? and session like 'voice:%' order by id",
                       (row_id,)).fetchall()
    con.close()
    return [(str(r), " ".join(str(c).split())) for r, c in rows]


def live_since(t0: float) -> list[dict]:
    """Basil's own record of each clip the desk mic sent since ``t0`` (data/voice_tests/live/index.jsonl)."""
    out = []
    try:
        for line in (ROOT / "data/voice_tests/live/index.jsonl").read_text(encoding="utf-8").splitlines()[-80:]:
            row = json.loads(line)
            if dt.datetime.fromisoformat(str(row.get("at"))).timestamp() >= t0 - 1:
                out.append(row)
    except (OSError, ValueError):
        pass
    return out


def last_row() -> int:
    con = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    row = con.execute("select coalesce(max(id), 0) from episodes").fetchone()[0]
    con.close()
    return int(row)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/voice_tests/loud")
    ap.add_argument("--label", default="run")
    ap.add_argument("--speaker", default="LG ULTRAGEAR")
    ap.add_argument("--voice", default="am_michael")
    ap.add_argument("--only", default="")
    ap.add_argument("--idle", type=float, default=0.0, help="say nothing for this many seconds and count what fires")
    ap.add_argument("--settle", type=float, default=11.0, help="quiet seconds after each case (his follow-up window)")
    args = ap.parse_args()

    import sounddevice as sd
    from kokoro_onnx import Kokoro

    from basil import wasapi

    api = next(i for i, a in enumerate(sd.query_hostapis()) if a["name"] == "Windows WASAPI")
    device = next(i for i, d in enumerate(sd.query_devices())
                  if d["hostapi"] == api and d["max_output_channels"] > 0 and args.speaker.lower() in d["name"].lower())
    out_rate = int(sd.query_devices(device)["default_samplerate"])
    tts = Kokoro(str(ROOT / "voices/kokoro/kokoro-v1.0.onnx"), str(ROOT / "voices/kokoro/voices-v1.0.bin"))
    wanted = [c for c in CASES if not args.only or c[0] in args.only.split(",")]
    clips = {text: clip(tts, text, args.voice) for _, parts, _ in wanted for _, text, _ in parts}

    if args.idle:
        # nobody speaks: count what the room alone sets off (tones, music dips, clips sent, answers)
        offset, row0, t0 = LOG.stat().st_size, last_row(), dt.datetime.now()
        time.sleep(args.idle)
        lines = [ln for ln in log_since(offset) if "pc mic levels" not in ln]
        count = {k: sum(1 for ln in lines if re.search(p, ln)) for k, p in {
            "music_down": r"music down", "clips_sent": r"pc mic: .*sending", "answers_spoken": r"streaming: spoke",
            "meant_for_basil": r"meant for Basil", "skipped_no_wake": r'no "hey basil" in it', "stays": r"stay as they are"}.items()}
        out = {"idle_s": args.idle, "from": f"{t0:%H:%M:%S}", "counts": count, "turns": turns_since(row0),
               "log": [ln[11:200] for ln in lines if re.search(r"music down|sending|spoke|meant for|not answered|ignored", ln)]}
        path = ROOT / args.out
        path.mkdir(parents=True, exist_ok=True)
        (path / f"{t0:%Y%m%d_%H%M%S}_{args.label}_idle.json").write_text(json.dumps(out, ensure_ascii=False, indent=2),
                                                                         encoding="utf-8")
        print(json.dumps({k: out[k] for k in ("idle_s", "from", "counts", "turns")}, ensure_ascii=False))
        return 0
    wasapi.com_init()
    state = wasapi.endpoint_volume(args.speaker)
    if state.get("muted"):
        print(f"{state.get('name')} is muted: pick another --speaker (this script changes no Windows setting)")
        return 1
    results = []
    try:
        for name, parts, want in wanted:
            offset, row0, t0 = LOG.stat().st_size, last_row(), time.time()
            ends, starts = [], []
            for wait, text, gain in parts:
                if wait:
                    time.sleep(wait)
                x, rate = clips[text]
                starts.append(dt.datetime.now().strftime("%H:%M:%S"))
                play(sd, device, x, rate, out_rate, gain)
                ends.append(time.time())
            deadline, lines = time.time() + 26, []
            while time.time() < deadline:
                time.sleep(1.0)
                lines = [ln for ln in log_since(offset) if "pc mic levels" not in ln]
                if any("spoke " in ln or "ignored" in ln or "not answered" in ln or "skipped" in ln for ln in lines) \
                        and time.time() - ends[-1] > 9:
                    break
            # "spoke N clips" is logged when the last sentence is queued, not when he stops talking: a long reply is
            # still playing. Wait out its length (about 14 characters a second) before the next line is spoken.
            talking = sum(len(c) for r, c in turns_since(row0) if r != "user") / 14.0
            since_spoke = time.time() - max([s for s in (stamp(ln) for ln in lines if "streaming: spoke" in ln) if s]
                                            or [time.time()])
            time.sleep(max(0.0, talking - since_spoke) + args.settle)
            lines = [ln for ln in log_since(offset) if "pc mic levels" not in ln]
            said = turns_since(row0)
            spoke = [ln for ln in lines if "streaming: spoke" in ln]
            sent = [ln for ln in lines if re.search(r"pc mic: .*sending", ln)]
            first_cue = next((stamp(ln) for ln in lines if "conversation speaker" in ln or "delivery cue" in ln), None)
            done = stamp(spoke[0]) if spoke else None
            live = live_since(t0)  # what the desk mic sent and what Basil did with each (built-in commands included)
            got = "answer" if spoke or any(r == "assistant" for r, _ in said) \
                or any(e.get("handled_by") in ("command", "brain") and len(str(e.get("heard", ""))) > 12 for e in live) \
                else "ignore"
            if want == "one":  # one question, then room talk inside his follow-up window: exactly one answer
                answers = sum(1 for e in live if e.get("handled_by") in ("command", "brain"))
                got = "one" if answers == 1 else f"{answers} answers"
            if want == "stop":
                got = "stop" if any(re.search(r"stop|cut off|barge|interrupt", ln, re.I) for ln in lines) else got
            results.append({
                "case": name, "want": want, "got": got, "ok": got == want,
                "asked": " / ".join(t for _, t, _ in parts), "loudness": [g for _, _, g in parts], "started": starts,
                "heard": [c for r, c in said if r == "user"], "reply": [c[:200] for r, c in said if r != "user"],
                "mic_sent": [f"{e.get('kind')}: {e.get('heard')!r} -> {e.get('handled_by')}" for e in live],
                "wakes_sent": len(sent), "cues": [m for ln in lines for m in re.findall(r"delivery cue (.*)$", ln)],
                "s_to_reply_done": round(done - ends[0], 1) if done else None,
                "s_to_first_sign": round(first_cue - ends[0], 1) if first_cue else None,
                "log": [ln[11:200] for ln in lines if re.search(
                    r"sending|heard \d+ chars|ignored|not answered|spoke|cue|stop|cut|skipped|meant for|left to it|"
                    r"TTS backend|falling back|ERROR|own voice|wake", ln)][:14],
            })
            r = results[-1]
            print(f"{'OK ' if r['ok'] else 'XX '}{name:<20} want {want:<6} got {got:<6} heard {r['heard']} "
                  f"reply {[x[:70] for x in r['reply']]} done {r['s_to_reply_done']} s", flush=True)
    finally:
        out = ROOT / args.out
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"{dt.datetime.now():%Y%m%d_%H%M%S}_{args.label}.json"
        path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print("saved", path, f"| {sum(r['ok'] for r in results)}/{len(results)} as expected")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
