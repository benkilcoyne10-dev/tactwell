"""Week capacity: this week as seven small bars of booked against free waking hours, from the real calendar.

Each day counts 8 AM to 9 PM (the same waking hours as "when am I free?"), merges overlapping events so a
double-booked hour counts once, ignores all-day events (a move or a trip isn't an hour-by-hour booking), and
clips events that run past the window or into the next day. Deadlines land on their day: Fresh Start steps,
coursework and key dates. Tapping a day shows its free blocks of 30 minutes or more, in order. The demo
calendar is never shown as the user's week.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from typing import Any

from .weekend import WAKING, _clock, _parse, busy_start, free_blocks

log = logging.getLogger(__name__)
MIN_BLOCK = 30  # minutes: shorter gaps aren't room for anything


def booked_minutes(day: date, events: list[dict[str, Any]], tz: Any,
                   window: tuple[time, time] = WAKING) -> int:
    """Minutes of ``window`` on ``day`` covered by timed events, overlaps counted once."""
    start = datetime.combine(day, window[0], tzinfo=tz)
    end = datetime.combine(day, window[1], tzinfo=tz)
    spans = []
    for ev in events:
        if ev.get("all_day"):
            continue
        s, f = _parse(ev.get("start"), tz), _parse(ev.get("end"), tz)
        if s is None or f is None:
            continue
        s, f = max(busy_start(ev, s), start), min(f, end)  # a flight books the trip to the airport too
        if f > s:
            spans.append((s, f))
    spans.sort()
    total, cursor = 0.0, start
    for s, f in spans:
        s = max(s, cursor)
        if f > s:
            total += (f - s).total_seconds() / 60
            cursor = f
    return int(round(total))


def day_capacity(day: date, events: list[dict[str, Any]], tz: Any, now: datetime | None = None,
                 deadlines: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    waking = int((datetime.combine(day, WAKING[1]) - datetime.combine(day, WAKING[0])).total_seconds() // 60)
    booked = booked_minutes(day, events, tz)
    cut = now if now is not None and now.date() == day else None
    blocks = [b for b in free_blocks(day, events, tz, WAKING, not_before=cut)
              if (b[1] - b[0]).total_seconds() >= MIN_BLOCK * 60]
    blocks.sort()
    return {
        "date": day.isoformat(), "label": day.strftime("%a"), "day": day.day, "today": bool(now and now.date() == day),
        "waking_min": waking, "booked_min": booked, "free_min": max(0, waking - booked),
        "blocks": [{"start": _clock(s), "end": _clock(f), "minutes": int((f - s).total_seconds() // 60)} for s, f in blocks],
        "deadlines": deadlines or [],
    }


class WeekCapacity:
    def __init__(self, clock: Any, google: Any = None, fresh: Any = None, coursework: Any = None,
                 keydates: Any = None) -> None:
        self.clock = clock
        self.google = google
        self.fresh = fresh
        self.coursework = coursework
        self.keydates = keydates

    async def _deadlines(self, first: date, last: date) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {}

        def add(day: Any, title: str, kind: str) -> None:
            key = str(day or "")[:10]
            if key and first.isoformat() <= key <= last.isoformat():
                out.setdefault(key, []).append({"title": title, "kind": kind})

        if self.fresh is not None and getattr(self.fresh, "available", False):
            for item in self.fresh.open_items():
                add(item.get("due"), str(item["title"]), "plan")
        if self.coursework is not None and getattr(self.coursework, "enabled", False) and \
                not getattr(self.coursework, "quiet", False):
            try:
                plan = await self.coursework.plan(14)
                for a in plan.get("items") or []:
                    if not a.get("done"):
                        add(a.get("due"), f"{a['course']} {a['title']}" if a.get("course") else str(a["title"]), "course")
            except Exception:  # noqa: BLE001 - the feed being down leaves coursework off the bars
                log.debug("coursework plan failed", exc_info=True)
        if self.keydates is not None:
            for k in self.keydates.upcoming(8):
                add(k.get("date"), str(k["title"]), "date")
        return out

    async def week(self) -> dict[str, Any]:
        if self.google is None or getattr(self.google, "name", "") == "fixture":
            return {"available": False, "reason": "Connect Google Calendar to see the week's room.", "days": []}
        now = self.clock.now()
        tz = now.tzinfo
        first = now.date()
        last = first + timedelta(days=6)
        try:
            events = await self.google.events(datetime.combine(first, time(0), tzinfo=tz),
                                              datetime.combine(last + timedelta(days=1), time(0), tzinfo=tz))
        except Exception as exc:  # noqa: BLE001
            log.warning("week capacity: calendar read failed: %s", exc)
            return {"available": False, "reason": "The calendar didn't answer just now.", "days": []}
        due = await self._deadlines(first, last)
        days = [day_capacity(first + timedelta(days=n), events, tz, now, due.get((first + timedelta(days=n)).isoformat()))
                for n in range(7)]
        roomiest = max(days[1:] or days, key=lambda d: d["free_min"])
        return {"available": True, "days": days, "window": f"{_clock(WAKING[0])} to {_clock(WAKING[1])}",
                "roomiest": roomiest["date"]}
