"""Anniversaries: the dates a friend would notice, said once, warmly, with what actually happened in between.

Two clocks:

* since setup (``Bond.met``, the first thing the user ever said to Basil): one month, 100 days, six months, a year;
* since the move-in (the Fresh Start plan's ``moved_in`` date; no date, no home marks): one month, a year.

Each one fires once, ever, on its day (or within two days after, if Basil was down that day), through the
notifier so quiet hours still hold, and between 9 AM and 9 PM. The line is never a greeting card: it carries
what the user can't easily total up himself (messages between them, plan steps finished since, moments kept in that
stretch). On its day it also shows as a quiet heads-up on Today. Nothing here is invented: with nothing to
count, the line is just the date.
"""
from __future__ import annotations

import calendar
import json
import logging
from datetime import date, datetime, timedelta
from typing import Any

from ..localpack import L, own

DEFAULT_MOVE_IN: date | None = own("anniversaries.move_in", None)  # no move-in date until the Fresh Start plan has one (tests set a date)

log = logging.getLogger(__name__)

FIRED = "anniversaries.fired"
GRACE_DAYS = 2  # still said if Basil was down on the day itself
SAY_FROM, SAY_UNTIL = 9, 21

# (id, clock, months, days, label, lead)
MARKS = own("anniversaries.marks", None) or (
    ("met-1m", "met", 1, 0, "one month together", "One month since we started, the user."),
    ("met-100d", "met", 0, 100, "100 days together", "A hundred days since we started."),
    ("met-6m", "met", 6, 0, "six months together", "Six months since we started, the user."),
    ("met-1y", "met", 12, 0, "a year together", "A year today since we started, the user."),
    ("home-1m", "home", 1, 0, "a month at Maple Ave", "A month at Maple Ave today."),
    ("home-1y", "home", 12, 0, "a year at Maple Ave", "A year at Maple Ave today, the user."),
)


def add_months(d: date, months: int) -> date:
    """Calendar months later, clamped to the month's last day (Jan 31 + 1 month = Feb 28)."""
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


class Anniversaries:
    def __init__(self, db: Any, clock: Any, bond: Any, fresh: Any = None, notifier: Any = None) -> None:
        self.db = db
        self.clock = clock
        self.bond = bond
        self.fresh = fresh
        self.notifier = notifier

    # ---------------------------------------------------------------- dates
    def met(self) -> date:
        return datetime.fromtimestamp(float(self.bond.met()), self.clock.tz).date()

    def move_in(self) -> date | None:  # None until the Fresh Start plan has a moved_in date
        if self.fresh is not None and getattr(self.fresh, "available", False):
            try:
                moved = (self.fresh.snapshot() or {}).get("moved_in")
                if moved:
                    return date.fromisoformat(str(moved)[:10])
            except (ValueError, Exception):  # noqa: BLE001
                log.debug("anniversaries: no move-in date from the plan", exc_info=True)
        return DEFAULT_MOVE_IN

    def marks(self) -> list[dict[str, Any]]:
        starts = {"met": self.met()}
        if (moved := self.move_in()) is not None:
            starts["home"] = moved
        out = []
        for mid, clock_, months, days, label, lead in MARKS:
            start = starts.get(clock_)
            if start is None:
                continue
            on = add_months(start, months) + timedelta(days=days)
            out.append({"id": mid, "clock": clock_, "start": start.isoformat(), "date": on.isoformat(),
                        "label": label, "lead": lead})
        return sorted(out, key=lambda m: m["date"])

    def fired(self) -> dict[str, str]:
        try:
            data = json.loads(self.db.get_setting(FIRED, "{}") or "{}")
        except json.JSONDecodeError:
            data = {}
        return data if isinstance(data, dict) else {}

    def upcoming(self, limit: int = 3) -> list[dict[str, Any]]:
        today = self.clock.now().date()
        done = self.fired()
        out = []
        for m in self.marks():
            on = date.fromisoformat(m["date"])
            if on >= today and m["id"] not in done:
                out.append({"id": m["id"], "label": m["label"], "date": m["date"], "days": (on - today).days})
        return out[:limit]

    def today(self) -> dict[str, Any] | None:
        """The anniversary due now (its day or the grace days after), not yet said."""
        today = self.clock.now().date()
        done = self.fired()
        for m in self.marks():
            on = date.fromisoformat(m["date"])
            if m["id"] not in done and on <= today <= on + timedelta(days=GRACE_DAYS):
                return m
        return None

    def on_day(self) -> dict[str, Any] | None:
        """The anniversary that is today, said or not (for the quiet heads-up line)."""
        today = self.clock.now().date().isoformat()
        return next((m for m in self.marks() if m["date"] == today), None)

    # ---------------------------------------------------------------- what happened in between
    def _talks(self, since: date) -> int:
        start = datetime.combine(since, datetime.min.time(), self.clock.tz).timestamp()
        try:
            return int(self.bond.talks_since(start))
        except Exception:  # noqa: BLE001
            return 0

    def _steps_done(self, since: date) -> list[str]:
        if self.fresh is None or not getattr(self.fresh, "available", False):
            return []
        start = datetime.combine(since, datetime.min.time(), self.clock.tz).timestamp()
        try:
            titles = {i["key"]: i["title"] for i in self.fresh.items()}
            status = self.fresh._status()
        except Exception:  # noqa: BLE001
            return []
        done = [(float(v.get("at") or 0), titles.get(k, k)) for k, v in status.items()
                if v.get("status") == "done" and float(v.get("at") or 0) >= start]
        return [t for _, t in sorted(done)]

    def _moments(self, since: date, until: date) -> list[str]:
        try:
            moments = self.bond.moments()
        except Exception:  # noqa: BLE001
            return []
        lo, hi = since.isoformat(), until.isoformat()
        return [m["text"] for m in moments if lo <= str(m.get("date", "")) <= hi and m.get("text")]

    def text(self, mark: dict[str, Any]) -> str:
        start = date.fromisoformat(mark["start"])
        today = self.clock.now().date()
        facts: list[str] = []
        talks = self._talks(start)
        if mark["clock"] == "met" and talks:
            facts.append(f"{talks} message{'s' if talks != 1 else ''} between us")
        steps = self._steps_done(start)
        if steps:
            since = "since the keys" if mark["clock"] == "home" else "in that time"
            facts.append(f"{len(steps)} plan step{'s' if len(steps) != 1 else ''} finished {since}")
        moments = self._moments(start, today)
        line = mark["lead"]
        on = date.fromisoformat(mark["date"])
        if on != today:  # said late (Basil was down on the day): the date, never "today"
            line = line.replace("today", f"as of {on:%b} {on.day}")
        if facts:
            line += " " + facts[0][:1].upper() + facts[0][1:] + "".join(f", {f}" for f in facts[1:]) + "."
        if moments:
            keep = moments[-2:]
            line += " Worth keeping: " + "; ".join(m.rstrip(".") for m in keep) + "."
        return line

    # ---------------------------------------------------------------- surfaces
    def heads_up(self) -> list[dict[str, Any]]:
        mark = self.on_day()
        if mark is None:
            return []
        return [{"key": f"anniv:{mark['id']}", "kind": "bond", "icon": "heart", "text": mark["lead"].rstrip("."),
                 "tone": "", "rank": 8, "urgent": False}]

    async def tick(self) -> str:
        """Say the due anniversary once, ever. Returns the line, or "" when nothing was said."""
        if self.notifier is None:
            return ""
        now = self.clock.now()
        if not SAY_FROM <= now.hour < SAY_UNTIL:
            return ""
        mark = self.today()
        if mark is None:
            return ""
        done = self.fired()
        done[mark["id"]] = now.isoformat(timespec="minutes")
        self.db.set_setting(FIRED, json.dumps(done))  # recorded first, so a failed send never repeats it
        line = self.text(mark)
        await self.notifier.notify("bond", line)
        return line

    def snapshot(self) -> dict[str, Any]:
        nxt = self.upcoming(1)
        return {"next": nxt[0] if nxt else None, "upcoming": self.upcoming(4), "said": self.fired()}


def register_anniversary_tools(registry: Any, anniv: Anniversaries) -> None:
    from ..skills.registry import Tool, obj_schema

    async def anniversaries(a: dict[str, Any], c: Any) -> Any:
        return anniv.snapshot()

    registry.register(Tool("anniversaries", "Upcoming anniversaries between you and the user (a month, 100 days, six "
                                            + L("months, a year since you started; a month and a year at Maple Ave) ") +
                                            "and which ones you've already marked. Use for 'when's our one month?'.",
                           obj_schema(), anniversaries, category="memory"))
