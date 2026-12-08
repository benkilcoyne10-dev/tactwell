"""One fresh clock line for every turn (Dec 7, fix list item 6).

Dec 7: Basil said "night mode" at 1 PM. Each turn's context stayed in the history with its own time, and the model
took the time of day from old turns. Now the clock line names the time, the part of the day, where Basil heard it
and the house mode in plain words, and says it is the only clock; old turns' context is dropped (brain/engine.py).
"""
from __future__ import annotations

from datetime import datetime


def part_of_day(hour: int) -> str:
    if 4 <= hour < 6:
        return "early morning"
    if 6 <= hour < 12:
        return "morning"
    if hour == 12:
        return "midday"
    if 13 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 21:
        return "evening"
    return "night"


def clock_line(now: datetime, station: str = "", mode: str = "") -> str:
    when = f"{now.strftime('%A, %B')} {now.day}, {now.year}, {now.strftime('%I:%M %p').lstrip('0')}"
    tz = now.strftime("%Z").strip()
    parts = [f"clock: {when}{' ' + tz if tz else ''} ({part_of_day(now.hour)})"]
    if station:
        parts.append(f"heard at {station}")
    if mode:
        parts.append(f"house mode: {mode}")
    return "; ".join(parts) + ". This is the only clock: take the time of day from here, never from earlier turns."
