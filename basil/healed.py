"""One line for the morning brief: Basil was brought back by the supervisor on his own overnight.

Reads data/logs/crashes.log (written by basil/supervise.py). Says nothing when nothing broke. A stop someone asked for
(Stop-Process from a work session, a second copy that backed off) isn't a heal, so it isn't counted.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

HEADER = re.compile(r"^==== (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) (.+?) ====\s*$")
NOT_A_HEAL = ("ended from outside", "another copy was already running")


def _clock(at: datetime) -> str:
    return at.strftime("%I:%M %p").lstrip("0")


def entries(log: Path, since: datetime, until: datetime) -> list[tuple[datetime, str]]:
    """(time, text) for each unasked stop or supervisor start in [since, until]; unreadable lines are skipped."""
    try:
        lines = log.read_text("utf-8", "replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        m = HEADER.match(line)
        if not m:
            continue
        try:
            at = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        text = m.group(2)
        if since <= at <= until and (text.startswith("Basil stopped") or text.startswith("No supervisor")) \
                and not any(n in text for n in NOT_A_HEAL):
            out.append((at, text))
    return out


def healed_overnight(log: Path, now: datetime, quiet_start: int = 21) -> dict[str, Any] | None:
    """{'count', 'last', 'line'} for the stretch since the last 9 PM, or None before noon's end / when nothing broke."""
    now = now.replace(tzinfo=None)
    if now.hour >= 12:
        return None
    since = (now - timedelta(days=1)).replace(hour=quiet_start, minute=0, second=0, microsecond=0)
    found = entries(log, since, now)
    if not found:
        return None
    last = found[-1][0]
    n = len(found)
    line = (f"Basil stopped on his own and the supervisor brought him back at {_clock(last)}." if n == 1 else
            f"Basil stopped on his own {n} times overnight and came back each time; the last was at {_clock(last)}.")
    return {"count": n, "last": last.isoformat(timespec="minutes"), "line": line}
