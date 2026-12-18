"""False wake accepts per hour, per room, from the voice lines in data/logs/basil.log.

Every ``voice: N bytes from <room>`` line is a clip captured after a wake. The lines that follow say what became of it:
no words, no wake word, "for someone else", "weren't for Basil" and "dropped a copy / my own reply" all mean the wake
had no request behind it (a false accept). A clip with none of those before the next clip is a request that was
answered. One number to judge a wake-threshold change by; it reads the log only (no mic, no speaker).

    .venv\\Scripts\\python.exe scripts\\wake_false_accepts.py                 # all of basil.log*
    .venv\\Scripts\\python.exe scripts\\wake_false_accepts.py --hours 24      # only the last 24 h of log time
    .venv\\Scripts\\python.exe scripts\\wake_false_accepts.py --log some.log  # another file
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parent.parent
STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ ")
CLIP = re.compile(r"voice: \d+ bytes from (\w+)")
# what a wake with no request behind it logs, one marker per outcome line
FALSE_MARKERS = ("no words in that clip", "no wake word in those", "for someone else", "weren't for Basil",
                 "dropped my own reply", "dropped a second copy")


def parse(lines: Iterable[str], since: datetime | None = None) -> dict:
    """{room: {"clips": n, "false": n}} plus the log's time span in hours under the key ``"_hours"``."""
    rooms: dict[str, dict[str, int]] = defaultdict(lambda: {"clips": 0, "false": 0})
    first = last = None
    room = None
    flagged = True
    for line in lines:
        m = STAMP.match(line)
        if not m:
            continue
        at = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
        if since and at < since:
            continue
        first = first or at
        last = at
        c = CLIP.search(line)
        if c:
            room, flagged = c.group(1), False
            rooms[room]["clips"] += 1
        elif room and not flagged and any(k in line for k in FALSE_MARKERS):
            rooms[room]["false"] += 1
            flagged = True
    hours = max((last - first).total_seconds() / 3600, 0.0) if first else 0.0
    return {"rooms": dict(rooms), "hours": hours}


def report(result: dict) -> list[str]:
    hours = result["hours"]
    if not result["rooms"]:
        return ["no wake clips in the log"]
    out = [f"log span {hours:.1f} h"]
    for room, r in sorted(result["rooms"].items()):
        rate = f"{r['false'] / hours:.2f}/h" if hours >= 1 else "n/a (under 1 h of log)"
        out.append(f"{room}: {r['false']} false of {r['clips']} wakes, {rate}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--log", help="one log file (default: every data/logs/basil.log*)")
    ap.add_argument("--hours", type=float, help="only the last N hours of log time")
    args = ap.parse_args(argv)
    files = [Path(args.log)] if args.log else sorted((ROOT / "data" / "logs").glob("basil.log*"))
    lines: list[str] = []
    for f in files:
        lines += f.read_text(encoding="utf-8", errors="replace").splitlines()
    lines.sort(key=lambda s: s[:23])  # rotated files arrive newest-last by name; order by stamp
    since = None
    if args.hours:
        stamps = [STAMP.match(s) for s in lines]
        stamps = [datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S") for m in stamps if m]
        since = max(stamps) - timedelta(hours=args.hours) if stamps else None
    print("\n".join(report(parse(lines, since))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
