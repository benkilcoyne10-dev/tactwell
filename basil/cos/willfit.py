"""Will it fit? Work that's due, against the free hours the user actually has before it's due.

Plan steps (his own minutes, or the total of their "make it smaller" steps) and coursework (sized from its steps
or its kind) due in the next two weeks, sorted by due date. Each deadline has to hold everything due by then, so
the hours add up: the first deadline where they don't fit gets one heads-up ("ENGL outline needs about 3 h; you
have 2 free hours before Mon 11 PM"). Free hours are waking hours (8 AM to 9 PM) not booked on the real calendar,
from now on. Silent whenever it fits, and silent without a real calendar.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from typing import Any

from .weekend import WAKING, free_blocks

log = logging.getLogger(__name__)
HORIZON_DAYS = 14
DUE_TIME = time(23, 0)  # a plan step due on a date is due by 11 PM that day


def free_minutes(now: datetime, due: datetime, events: list[dict[str, Any]]) -> int:
    """Waking minutes from ``now`` until ``due`` that the calendar leaves free."""
    tz = now.tzinfo
    total = 0
    day = now.date()
    while day <= due.date():
        end = WAKING[1] if day < due.date() else min(WAKING[1], due.timetz().replace(tzinfo=None))
        if end > WAKING[0]:
            for s, f in free_blocks(day, events, tz, (WAKING[0], end), not_before=now if day == now.date() else None):
                total += int((f - s).total_seconds() // 60)
        day += timedelta(days=1)
    return total


def _hours(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} min"
    h = minutes / 60
    return f"{h:.0f} h" if abs(h - round(h)) < 0.15 else f"{h:.1f} h"


def _when(due: datetime, now: datetime) -> str:
    days = (due.date() - now.date()).days
    clock = due.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
    day = "today" if days == 0 else "tomorrow" if days == 1 else f"{due:%a}" if days < 7 else f"{due:%b} {due.day}"
    return f"{day} {clock}"


def first_squeeze(tasks: list[dict[str, Any]], now: datetime, events: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The earliest deadline that can't hold everything due by then; None when it all fits."""
    tasks = sorted((t for t in tasks if t["minutes"] > 0 and t["due"] > now), key=lambda t: t["due"])
    needed = 0
    for n, t in enumerate(tasks):
        needed += t["minutes"]
        free = free_minutes(now, t["due"], events)
        if needed > free:
            group = tasks[:n + 1]
            return {"task": t, "group": group, "needed": needed, "free": free}
    return None


def _free_words(minutes: int) -> str:
    if minutes <= 0:
        return "no free time"
    if minutes < 60:
        return f"{minutes} free minutes"
    h = minutes / 60
    if abs(h - round(h)) < 0.15:
        return f"{round(h)} free hour{'' if round(h) == 1 else 's'}"
    return f"{h:.1f} free hours"


def line(squeeze: dict[str, Any], now: datetime) -> str:
    t, group = squeeze["task"], squeeze["group"]
    if len(group) == 1:
        head = f"{t['title']} needs about {_hours(t['minutes'])}"
    else:
        names = [g["title"] for g in group[-2:]]
        more = len(group) - 2
        head = f"{' and '.join(names)}{f' (and {more} more)' if more > 0 else ''} need about {_hours(squeeze['needed'])} together"
    return f"{head}; you have {_free_words(squeeze['free'])} before {_when(t['due'], now)}."


class WillItFit:
    def __init__(self, clock: Any, google: Any = None, fresh: Any = None, coursework: Any = None,
                 smaller: Any = None) -> None:
        self.clock = clock
        self.google = google
        self.fresh = fresh
        self.coursework = coursework
        self.smaller = smaller

    async def tasks(self, now: datetime) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        last = now.date() + timedelta(days=HORIZON_DAYS)
        if self.fresh is not None and getattr(self.fresh, "available", False):
            for i in self.fresh.open_items():
                try:
                    due_day = date.fromisoformat(str(i.get("due") or "")[:10])
                except ValueError:
                    continue
                if due_day > last:
                    continue
                minutes = int(i.get("minutes") or 0)
                if self.smaller is not None:
                    try:
                        split = self.smaller.cached(i["title"], i.get("key", ""))
                        if split and split.get("total_min"):
                            minutes = int(split["total_min"])
                    except Exception:  # noqa: BLE001
                        pass
                out.append({"title": i["title"], "minutes": minutes, "key": f"plan:{i.get('key', '')}",
                            "due": datetime.combine(due_day, DUE_TIME, tzinfo=now.tzinfo)})
        if self.coursework is not None and getattr(self.coursework, "enabled", False) and \
                not getattr(self.coursework, "quiet", False):
            try:
                plan = await self.coursework.plan(HORIZON_DAYS)
            except Exception:  # noqa: BLE001
                plan = {"items": []}
            for a in plan.get("items") or []:
                if a.get("done"):
                    continue
                try:
                    due = datetime.fromisoformat(str(a["due"]))
                except (KeyError, ValueError):
                    continue
                due = due if due.tzinfo else due.replace(tzinfo=now.tzinfo)
                if a.get("all_day"):  # due that day, so the whole day is still his
                    due = due.replace(hour=23, minute=59)
                title = f"{a['course']} {a['title']}" if a.get("course") else str(a["title"])
                out.append({"title": title, "minutes": int(a.get("minutes") or 0), "key": f"course:{a.get('uid', '')}",
                            "due": due})
        return out

    async def heads_up(self, now: datetime | None = None) -> list[dict[str, Any]]:
        if self.google is None or getattr(self.google, "name", "") == "fixture":
            return []
        now = now or self.clock.now()
        tasks = await self.tasks(now)
        if not tasks:
            return []
        last = max(t["due"] for t in tasks)
        try:
            events = await self.google.events(now, last + timedelta(hours=1))
        except Exception:  # noqa: BLE001
            log.debug("will it fit: calendar read failed", exc_info=True)
            return []
        squeeze = first_squeeze(tasks, now, events)
        if squeeze is None:
            return []
        return [{"key": f"fit:{squeeze['task']['key']}:{now:%Y-%m-%d}", "kind": "fit", "icon": "calendar",
                 "text": line(squeeze, now), "tone": "warn", "rank": 3, "urgent": False}]
