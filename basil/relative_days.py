"""Day words in text written on one day and read on another.

An email summary saved on Thursday that says "tomorrow's flight" is about Friday, so read on Friday it should
say "today's flight", and read on Saturday, "Friday's flight". Days that have passed get their weekday name
("Thursday night", not "last night", which reads wrong next to a future tense like "he'll call"), a day more
than six days away gets its date, and text written today is left alone.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

_WORDS = re.compile(r"\b(today|tomorrow|yesterday|tonight)('s)?(?:\s+(morning|afternoon|evening|night))?\b"
                    r"|\bthis (morning|afternoon|evening)\b", re.I)
_OFFSET = {"today": 0, "tomorrow": 1, "yesterday": -1, "tonight": 0}


def _day(target: date, today: date) -> str:
    delta = (target - today).days
    if delta == 0:
        return "today"
    if delta == 1:
        return "tomorrow"
    if -6 <= delta <= 6:
        return f"{target:%A}"
    return f"{target:%a %b} {target.day}"


def shift_relative(text: str, written: date, today: date) -> str:
    """``text`` as it should read on ``today``, given it was written on ``written``."""
    if not text or written >= today:
        return text

    def swap(m: re.Match[str]) -> str:
        if m.group(4):  # "this morning / afternoon / evening": the part of the day it was written
            part = m.group(4).lower()
            out = f"{_day(written, today)} {part}"
        else:
            base = m.group(1).lower()
            day = _day(written + timedelta(days=_OFFSET[base]), today)
            part = "night" if base == "tonight" else (m.group(3) or "").lower()
            if not part:
                out = day
            elif day == "today":  # "tomorrow morning" written yesterday is "this morning", not "today morning"
                out = "tonight" if part == "night" else f"this {part}"
            else:
                out = f"{day} {part}"
            if m.group(2):
                out += "'s"
        return out[:1].upper() + out[1:] if m.group(0)[:1].isupper() else out

    return _WORDS.sub(swap, text)
