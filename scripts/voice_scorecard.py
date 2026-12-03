"""Voice scorecard: how Basil's hearing and speaking went, day by day, from what he already records.

For whoever works on Basil's audio (the user, Nov 29: "build it for you. I dont want more metrics I want results"): run it
before and after a change to see whether it helped. It only reads data/logs/basil.log* and data/basil.db; Basil
never shows or says any of this.

    .venv\\Scripts\\python.exe scripts\\voice_scorecard.py            # every day on record
    .venv\\Scripts\\python.exe scripts\\voice_scorecard.py --days 2   # the last two
    .venv\\Scripts\\python.exe scripts\\voice_scorecard.py --misses   # plus the turns counted as misheard

"Heard right" is a proxy, not a label: a turn counts as misheard when the words loop ("Yes. Yes. Yes."), or
Basil's reply says he couldn't make it out. A wrong word he answered anyway isn't caught.
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sqlite3
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIONS = {"voice:living_room": "desk", "voice:tablet": "tablet", "voice:phone": "phone"}
# Basil saying he didn't get it
UNSURE = re.compile(r"mangl|garbl|chew|cut off|came through as|can't tell if that|couldn't make|lost the thread|"
                    r"can't make sense|not sure what you|say it again|didn't catch|stuck in a loop", re.I)
NOT_FOR_HIM = re.compile(r"wasn't for me|not you talking to me|video playing|picked up music|stay out of it", re.I)


def when(ts: object) -> dt.datetime | None:
    try:
        return dt.datetime.fromtimestamp(float(ts))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        try:
            return dt.datetime.fromisoformat(str(ts)[:19])
        except ValueError:
            return None


def loops(text: str) -> bool:
    words = re.findall(r"[a-z']+", text.lower())
    return len(words) >= 6 and max(words.count(w) for w in set(words)) >= max(5, len(words) * 0.6)


def turns(db: Path) -> dict[tuple[str, str], dict[str, object]]:
    out: dict[tuple[str, str], dict[str, object]] = defaultdict(
        lambda: {"turns": 0, "misheard": 0, "loops": 0, "room_talk": 0, "misses": []})
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    rows = con.execute("select ts, session, role, content from episodes where session like 'voice:%' order by id").fetchall()
    con.close()
    for i, (ts, session, role, content) in enumerate(rows):
        t = when(ts)
        if role != "user" or t is None:
            continue
        reply = next((str(r[3]) for r in rows[i + 1:i + 3] if r[1] == session and r[2] != "user"), "")
        cell = out[(t.strftime("%m-%d"), STATIONS.get(session, session))]
        cell["turns"] += 1  # type: ignore[operator]
        said = " ".join(str(content).split())
        if loops(said):
            cell["loops"] += 1  # type: ignore[operator]
        if NOT_FOR_HIM.search(reply[:260]):
            cell["room_talk"] += 1  # type: ignore[operator]
        if loops(said) or (UNSURE.search(reply[:260]) and "came through clean" not in reply[:260]):
            cell["misheard"] += 1  # type: ignore[operator]
            cell["misses"].append(f"{t:%H:%M} {said[:90]}")  # type: ignore[attr-defined]
    return out


def logs(folder: Path) -> dict[str, dict[str, object]]:
    out: dict[str, dict[str, object]] = defaultdict(lambda: {
        "restarts": 0, "uptimes": [], "sent": 0, "ignored": 0, "spoke": 0, "first": [], "wrong_speaker": 0,
        "off_emeet_s": 0.0, "rereads": 0, "own_voice": 0})
    files = sorted(folder.glob("basil.log*"), key=lambda p: p.stat().st_mtime)
    day, clock, off_since = "", None, None
    for path in files:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"(\d{4})-(\d\d)-(\d\d) (\d\d):(\d\d):(\d\d)", line)
            if m:
                clock = dt.datetime(*map(int, m.groups()))
                day = clock.strftime("%m-%d")
            if not day:
                continue
            d = out[day]
            if (m := re.search(r"Basil stopped after (\d+)s", line)):
                d["restarts"] += 1  # type: ignore[operator]
                d["uptimes"].append(int(m.group(1)))  # type: ignore[attr-defined]
            elif re.search(r"pc mic: .*sending$", line):
                d["sent"] += 1  # type: ignore[operator]
            elif re.search(r"no wake word in those|was for someone else|not answered", line):
                d["ignored"] += 1  # type: ignore[operator]
            elif (m := re.search(r"spoke \d+ clips, first ([\d.]+)s", line)):
                d["spoke"] += 1  # type: ignore[operator]
                d["first"].append(float(m.group(1)))  # type: ignore[attr-defined]
            elif re.search(r"no speaker named like|isn't connected; playing on|no speaker at the desk", line):
                d["wrong_speaker"] += 1  # type: ignore[operator]
            elif "Windows' speakers changed" in line:
                d["rereads"] += 1  # type: ignore[operator]
            elif "his own voice" in line:
                d["own_voice"] += 1  # type: ignore[operator]
            # time the desk mic wasn't the EMEET (only days it's the preferred mic: the warning exists)
            if "pc mic: listening on" in line and clock:
                on_emeet = "EMEET" in line
                if not on_emeet and off_since is None:
                    off_since = clock
                elif on_emeet and off_since is not None:
                    d["off_emeet_s"] += (clock - off_since).total_seconds()  # type: ignore[operator]
                    off_since = None
    if off_since is not None and clock is not None and day:
        out[day]["off_emeet_s"] += (clock - off_since).total_seconds()  # type: ignore[operator]
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--days", type=int, default=0, help="only the last N days")
    ap.add_argument("--misses", action="store_true", help="list the turns counted as misheard")
    args = ap.parse_args()
    by_turn, by_log = turns(ROOT / "data" / "basil.db"), logs(ROOT / "data" / "logs")
    days = sorted({d for d, _ in by_turn} | set(by_log))
    if args.days:
        days = days[-args.days:]
    for day in days:
        g = by_log.get(day)
        print(f"== {day} ==")
        for station in ("desk", "tablet", "phone"):
            c = by_turn.get((day, station))
            if not c:
                continue
            n, bad = int(c["turns"]), int(c["misheard"])  # type: ignore[call-overload]
            print(f"  {station:<6} {n:>3} turns, heard right {n - bad}/{n} ({100 * (n - bad) // n}%)"
                  f", loops {c['loops']}, room talk answered {c['room_talk']}")
            if args.misses:
                for miss in c["misses"]:  # type: ignore[attr-defined]
                    print(f"           - {miss}")
        if g:
            ups, first = g["uptimes"], g["first"]
            print(f"  desk mic: {g['sent']} clips after a wake, {g['ignored']} dropped, {g['spoke']} answers spoken, "
                  f"{g['own_voice']} of his own voice skipped")
            print(f"  desk off the EMEET {float(g['off_emeet_s']) / 60:.0f} min, wrong-speaker answers "  # type: ignore[arg-type]
                  f"{g['wrong_speaker']}, speaker-list re-reads {g['rereads']}")
            print(f"  restarts {g['restarts']}"
                  + (f", median run {statistics.median(ups) / 60:.1f} min" if ups else "")  # type: ignore[arg-type]
                  + (f"; voice starts in {statistics.median(first):.1f} s (median)" if first else ""))  # type: ignore[arg-type]


if __name__ == "__main__":
    main()
