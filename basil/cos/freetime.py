"""Free time finder: "When am I free this weekend?", "Do I have an hour tomorrow afternoon?".

Answered instantly from the user's real calendar (never the fixture), with no model call: the free stretches of 30
minutes or more inside waking hours (8 AM to 9 PM; mornings end at noon, afternoons at 5), from now on today.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, time, timedelta
from typing import Any

from .weekend import free_blocks

log = logging.getLogger(__name__)

PARTS = {"morning": (time(8), time(12)), "afternoon": (time(12), time(17)), "evening": (time(17), time(21)),
         "tonight": (time(17), time(21)), "day": (time(8), time(21))}
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_FREE = re.compile(r"^(?:when am i free|when'?s my free time|what does my free time look like|when do i have (?:free )?time"
                   r"|am i free|where'?s my free time)\b\s*(?P<when>.*)$")
_HAVE = re.compile(r"^(?:do i have|have i got|is there|got)\s+(?:an?|one|(?P<n>\d+(?:\.\d+)?|two|three|four|half an?))?\s*"
                   r"(?P<unit>hours?|minutes?|mins?|time|free time|a free hour)?\s*(?:free\s*)?(?P<when>.*)$")
_WORDS = {"two": 2, "three": 3, "four": 4}


def _clock(t: datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def _span(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return f"{h} h" if not m and h else f"{h}.5 h" if m == 30 and h else f"{h} h {m} m" if h else f"{m} min"


def parse(text: str, today: date) -> dict[str, Any] | None:
    """{"days": [...], "part": "afternoon", "need": minutes, "yesno": bool} or None."""
    t = re.sub(r"\s+", " ", re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip().lower())).rstrip("?.! ")
    need, yesno = 30, False
    m = _FREE.match(t)
    if m:
        when = m.group("when")
    else:
        m = _HAVE.match(t)
        if not m or not (m.group("unit") or m.group("n")) or not m.group("when"):
            return None
        yesno = True
        n = m.group("n") or ""
        unit = m.group("unit") or "hour"
        qty = 0.5 if n.startswith("half") else float(_WORDS.get(n, n) or 1)
        need = max(15, int(qty * (1 if unit.startswith("min") else 60))) if "time" not in unit else 30
        when = m.group("when")
    when = when.replace("this ", "").strip()
    days: list[date] = []
    asked = text.lower()
    if re.search(r"\b(?:\d{1,2}(?:st|nd|rd|th)|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d{1,2})\b", asked):
        return None  # a date: the model reads the calendar for it, never today's answer
    if "day after tomorrow" in asked:
        days = [today + timedelta(days=2)]
    elif "next weekend" in asked:
        sat = today + timedelta(days=(5 - today.weekday()) % 7 + (0 if today.weekday() == 6 else 7))
        days = [sat, sat + timedelta(days=1)]
    elif "next week" in asked:
        monday = today + timedelta(days=7 - today.weekday())
        days = [monday + timedelta(days=i) for i in range(7)]
    elif "weekend" in when:
        sat = today + timedelta(days=(5 - today.weekday()) % 7)
        days = [sat, sat + timedelta(days=1)] if today.weekday() != 6 else [today]
    elif "week" in when:
        days = [today + timedelta(days=i) for i in range(7 - today.weekday())]
    elif "tomorrow" in when:
        days = [today + timedelta(days=1)]
    else:
        for i, name in enumerate(DAYS):
            if re.search(rf"\b{name}\b", when):
                days = [today + timedelta(days=(i - today.weekday()) % 7 or 7)]
                break
    if not days:
        if when and not re.search(r"\b(today|now|morning|afternoon|evening|tonight|day)\b", when):
            return None  # "am I free to talk about X": not a calendar question
        days = [today]
    part = next((p for p in ("morning", "afternoon", "evening", "tonight") if p in when), "day")
    return {"days": days, "part": part, "need": need, "yesno": yesno}


class FreeTime:
    def __init__(self, clock: Any, google: Any = None) -> None:
        self.clock = clock
        self.google = google

    async def answer(self, text: str) -> str | None:
        now = self.clock.now()
        asked = parse(text, now.date())
        if asked is None:
            return None
        if self.google is None or getattr(self.google, "name", "") == "fixture":
            return "I can't see your real calendar right now, so I can't say when you're free."
        days, window, need = asked["days"], PARTS[asked["part"]], asked["need"]
        try:
            start = datetime.combine(days[0], time(0), tzinfo=now.tzinfo)
            events = await self.google.events(start, start + timedelta(days=len(days)))
        except Exception:  # noqa: BLE001
            log.debug("free time lookup failed", exc_info=True)
            return "I couldn't reach your calendar just now."
        found: list[tuple[date, list[tuple[datetime, datetime]]]] = []
        for day in days:
            blocks = free_blocks(day, events, now.tzinfo, window, not_before=now if day == now.date() else None)
            blocks = sorted((b for b in blocks if (b[1] - b[0]).total_seconds() >= need * 60), key=lambda b: b[0])
            found.append((day, blocks))
        label = lambda d: "today" if d == now.date() else "tomorrow" if d == now.date() + timedelta(days=1) else f"{d:%A}"  # noqa: E731
        part = "" if asked["part"] == "day" else f" {asked['part']}" if asked["part"] != "tonight" else " evening"
        if asked["yesno"]:
            day, blocks = next((f for f in found if f[1]), found[0])
            if blocks:
                s, e = blocks[0]
                return f"Yes: {label(day)} {_clock(s)} to {_clock(e)} is open ({_span(int((e - s).total_seconds() // 60))})."
            where = f"{label(day)}{part} has" if len(found) == 1 else f"none of those {len(found)} days{part} has"
            return f"No: {where} no {_span(need)} free."
        lines = []
        for day, blocks in found:
            if not blocks:
                lines.append(f"{label(day).capitalize()}{part}: booked.")
                continue
            spans = [f"{_clock(s)} to {_clock(e)}" for s, e in blocks[:3]]
            total = sum(int((e - s).total_seconds() // 60) for s, e in blocks)
            lines.append(f"{label(day).capitalize()}{part}: free {', '.join(spans[:-1]) + ' and ' + spans[-1] if len(spans) > 1 else spans[0]}"
                         f" ({_span(total)}).")
        return " ".join(lines)
