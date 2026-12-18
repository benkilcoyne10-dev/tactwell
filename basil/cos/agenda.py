"""Calendar asks: "what's tomorrow look like?", "do I have anything after 5?", "what's my next meeting?".

Answered instantly from the user's real calendar (never the fixture), with no model call. A question that names anything
but a day (a date, a person, a place) is left to the model.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, time, timedelta
from typing import Any

from .freetime import DAYS, _clock

log = logging.getLogger(__name__)

SHOWN = 5  # events read out for one day before "and N more"
AHEAD_DAYS = 30  # how far "my next meeting" looks

_DAY = (r"(?:(?:for |on )?(?P<day>today|tonight|tomorrow|(?:this |the )?weekend|this week|next week|(?:this |on )?"
        r"(?:" + "|".join(DAYS) + r")))")
_EVENTS = r"(?:meetings?|events?|things?|appointments?)"
_ASKS = [
    ("list", rf"(?:what'?s|what is) (?:on )?(?:my )?(?:calendar|schedule|agenda)(?: look(?:s|ing)? like)?(?: {_DAY})?"),
    ("list", rf"what do i have(?: on(?: my calendar)?)? {_DAY}"),
    ("list", rf"(?:what'?s|what is|what does) {_DAY} look(?:ing)? like"),
    ("list", rf"(?:what'?s|what is) on {_DAY}"),
    ("list", rf"do i have (?:anything|any {_EVENTS})(?: on(?: my calendar)?)? {_DAY}"),
    ("after", rf"(?:do i have|is there) (?:anything|something)(?: on)?(?: {_DAY})? after (?P<hour>\d{{1,2}})"
              rf"(?::(?P<minute>\d\d))? ?(?P<half>a\.?m\.?|p\.?m\.?)?(?: {_DAY.replace('<day>', '<day2>')})?"),
    ("first", rf"(?:what time is|when is|when'?s|what'?s) my first (?:thing|meeting|event|appointment)(?: {_DAY})?"),
    ("first", rf"(?:when|what time) does my day start(?: {_DAY})?"),
    ("last", rf"(?:what time is|when is|when'?s|what'?s) my last (?:thing|meeting|event|appointment)(?: {_DAY})?"),
    ("count", rf"how many {_EVENTS} (?:do i have|have i got|are on my calendar)(?: {_DAY})?"),
    ("next", rf"(?:what'?s|what is|when'?s|when is) my next (?:meeting|event|appointment)"),
    ("next", r"(?:what'?s|what is) next on my (?:calendar|schedule)"),
]
_PATTERNS = [(kind, re.compile(rx)) for kind, rx in _ASKS]


def _days(word: str, today: date) -> list[date]:
    word = re.sub(r"^(?:this |the |on )", "", word) if word not in ("this week",) else word
    if word in ("today", "tonight"):
        return [today]
    if word == "tomorrow":
        return [today + timedelta(days=1)]
    if word == "weekend":
        if today.weekday() == 6:
            return [today]
        sat = today + timedelta(days=(5 - today.weekday()) % 7)
        return [sat, sat + timedelta(days=1)]
    if word == "this week":
        return [today + timedelta(days=i) for i in range(7 - today.weekday())]
    if word == "next week":
        monday = today + timedelta(days=7 - today.weekday())
        return [monday + timedelta(days=i) for i in range(7)]
    return [today + timedelta(days=(DAYS.index(word) - today.weekday()) % 7 or 7)]


def parse(text: str, today: date) -> dict[str, Any] | None:
    """{"kind": "list"|"after"|"first"|"last"|"count"|"next", "days": [...], "after": time|None} or None."""
    t = re.sub(r"\s+", " ", re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip().lower())).rstrip("?.! ")
    t = t.replace("’", "'")
    for kind, rx in _PATTERNS:
        m = rx.fullmatch(t)
        if not m:
            continue
        got = m.groupdict()
        word = got.get("day") or got.get("day2") or "today"
        after = None
        if kind == "after":
            hour, half = int(got["hour"]), (got["half"] or "").replace(".", "")
            if hour > 23 or (half and not 1 <= hour <= 12):
                return None
            if half:
                hour = hour % 12 + (12 if half == "pm" else 0)
            elif 1 <= hour <= 7:  # "after 5" means the afternoon
                hour += 12
            after = time(hour, min(int(got["minute"] or 0), 59))
        return {"kind": kind, "days": _days(word, today), "after": after}
    return None


def _when(value: Any, tz: Any) -> datetime:
    dt = datetime.fromisoformat(str(value))
    return dt.astimezone(tz) if dt.tzinfo else dt.replace(tzinfo=tz)


def on_day(events: list[dict[str, Any]], day: date, tz: Any) -> tuple[list[tuple[datetime, datetime, str]], list[str]]:
    """(timed events that day as (start, end, title), sorted; all-day titles). Unreadable events are skipped."""
    timed, whole = [], []
    lo = datetime.combine(day, time(0), tzinfo=tz)
    hi = lo + timedelta(days=1)
    for ev in events:
        title = str(ev.get("title") or "(no title)")
        try:
            if ev.get("all_day"):
                first = date.fromisoformat(str(ev["start"])[:10])
                end = date.fromisoformat(str(ev.get("end") or ev["start"])[:10])
                if first <= day < max(end, first + timedelta(days=1)):  # the end date is exclusive
                    whole.append(title)
                continue
            start = _when(ev["start"], tz)
            stop = _when(ev.get("end") or ev["start"], tz)
        except (KeyError, ValueError):
            continue
        if start < hi and (stop > lo or start >= lo):
            timed.append((start, stop, title))
    return sorted(timed), whole


def _join(parts: list[str]) -> str:
    return "; ".join(parts[:SHOWN]) + (f"; and {len(parts) - SHOWN} more" if len(parts) > SHOWN else "")


def _label(day: date, today: date) -> str:
    return "today" if day == today else "tomorrow" if day == today + timedelta(days=1) else f"{day:%A}"


class Agenda:
    def __init__(self, clock: Any, google: Any = None) -> None:
        self.clock = clock
        self.google = google

    async def answer(self, text: str) -> str | None:
        now = self.clock.now()
        today, tz = now.date(), now.tzinfo
        asked = parse(text, today)
        if asked is None:
            return None
        if self.google is None or getattr(self.google, "name", "") == "fixture":
            return "I can't see your real calendar right now."
        kind, days = asked["kind"], asked["days"]
        last = today + timedelta(days=AHEAD_DAYS) if kind == "next" else days[-1]
        try:
            start = datetime.combine(today if kind == "next" else days[0], time(0), tzinfo=tz)
            events = await self.google.events(start, datetime.combine(last + timedelta(days=1), time(0), tzinfo=tz))
        except Exception:  # noqa: BLE001
            log.debug("calendar lookup failed", exc_info=True)
            return "I couldn't reach your calendar just now."
        if kind == "next":
            return self._next(events, now)
        lines, count = [], 0
        for day in days:
            timed, whole = on_day(events, day, tz)
            if asked["after"] is not None:
                cut = datetime.combine(day, asked["after"], tzinfo=tz)
                timed, whole = [e for e in timed if e[1] > cut], []
            elif day == today and kind in ("list", "first"):
                timed = [e for e in timed if e[1] > now]  # what's over is over
            count += len(timed) + len(whole)
            if not timed and not whole:
                continue
            label = _label(day, today)
            if kind in ("first", "last"):
                if not timed:
                    lines.append(f"{label.capitalize()}: only all day, {_join(whole)}.")
                    continue
                s, _, title = timed[0] if kind == "first" else max(timed, key=lambda e: e[1])
                lines.append(f"Your {kind} thing {label} is {title}, at {_clock(s)}.")
                continue
            parts = [f"{title} at {_clock(s)}" if s.date() == day else f"{title}, already going" for s, _, title in timed]
            parts += [f"{title}, all day" for title in whole]
            lines.append(f"{label.capitalize()}: {_join(parts)}.")
        span = self._span_name(days, today)
        if kind == "count":
            if not count:
                return f"Nothing on your calendar {span}."
            return f"{count} thing{'s' if count != 1 else ''} on your calendar {span}."
        if not lines:
            if asked["after"] is not None:
                return f"Nothing after {_clock(datetime.combine(days[0], asked['after']))} {span}."
            left = "left " if days == [today] else ""
            return f"Nothing {left}on your calendar {span}."
        if kind == "after":
            return f"Yes. {' '.join(lines)}"
        return " ".join(lines)

    @staticmethod
    def _span_name(days: list[date], today: date) -> str:
        if len(days) == 1:
            label = _label(days[0], today)
            return label if label in ("today", "tomorrow") else f"on {label}"
        if days[0].weekday() == 5 and len(days) == 2:
            return "this weekend"
        return "next week" if days[0] > today else "the rest of this week"

    def _next(self, events: list[dict[str, Any]], now: datetime) -> str:
        coming = []
        for ev in events:
            if ev.get("all_day"):
                continue
            try:
                start = _when(ev["start"], now.tzinfo)
            except (KeyError, ValueError):
                continue
            if start > now:
                coming.append((start, str(ev.get("title") or "(no title)")))
        if not coming:
            return f"Nothing on your calendar in the next {AHEAD_DAYS} days."
        start, title = min(coming)
        gap = (start.date() - now.date()).days
        day = _label(start.date(), now.date()) if gap < 7 else f"{start:%A, %B} {start.day}"
        return f"Next on your calendar: {title}, {day} at {_clock(start)}."
