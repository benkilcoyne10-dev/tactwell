"""One short evening line for the unasked lines that waited past the day's budget.

Default to silence (research nudge-budget-research): lines held by the daily cap (cos/daybudget.py) are read
once, at the evening hour, as "Three things waited today: ...". Only a held line that names something specific
(a number, a day, a name: nagfilter.relevance at or above the floor) is worth it, and an empty day says nothing.
Lines held on an earlier day are old news and are dropped, never read.
"""
from __future__ import annotations

import re
from typing import Any

from ..nagfilter import FLOOR, relevance

EVENING_HM = "19:00"
SHOW_MAX = 3
LINE_MAX = 110
_WORDS = {1: "One thing", 2: "Two things", 3: "Three things"}


def _short(text: str) -> str:
    first = re.split(r"(?<=[.!?])\s+", " ".join(text.split()), maxsplit=1)[0].rstrip(".!? ")
    return first if len(first) <= LINE_MAX else first[:LINE_MAX - 1].rstrip() + "…"


def compose(held: list[dict[str, Any]], today: str) -> str | None:
    """The evening line for today's held lines, or None when none of them is worth saying."""
    seen: set[str] = set()
    picks: list[str] = []
    for h in sorted((h for h in held if h.get("day") == today), key=lambda h: -float(h.get("score", 0))):
        text = _short(str(h.get("text") or ""))
        if not text or text.lower() in seen or relevance(text) < FLOOR:
            continue
        seen.add(text.lower())
        picks.append(text)
    if not picks:
        return None
    shown, extra = picks[:SHOW_MAX], len(picks) - SHOW_MAX
    line = f"{_WORDS[len(shown)]} waited today: {'; '.join(shown)}."
    return line + (f" And {extra} more in the console." if extra > 0 else "")


def due(now_hm: str, done_day: str, today: str, start: str = EVENING_HM) -> bool:
    """True from the evening hour on, once a day."""
    return now_hm >= start and done_day != today
