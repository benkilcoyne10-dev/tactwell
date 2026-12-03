"""Where the week went (BACKLOG §23): The user's hours this week by area, against what he intended.

The areas: each mission (campaign, coaching, home, training) from "where did my hours go?" (cos/missionhours,
against the hours "plan my week" set aside), work and family from the rest of this week's real calendar events,
and sleep from his real Garmin nights since Monday, against his own usual night (the four-week median,
cos/bedtime.usual_sleep). Work and family have no plan to compare with, so they're just hours.

Plain code, no model call. A demo calendar is never read and demo health rows never count.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

from .bedtime import REAL, usual_sleep
from .missionhours import MAX_EVENT_MIN, classify

log = logging.getLogger(__name__)

CAL_TIMEOUT_S = 8.0
AREA = {"school-board": "Campaign", "coaching": "Coaching", "maple-ave": "Home", "strength": "Training"}
WORK = re.compile(r"\b(?:work|shift|greenheck|ymca|job|interview|meeting with (?:hr|recruiter)|onboarding call)\b", re.I)
FAMILY = re.compile(r"\b(?:mom|dad|family|sister|brother|date night)\b", re.I)
_ASK = re.compile(r"^(?:basil[, ]+)?(?:where (?:did|has) (?:my|the) week go(?:ne)?|where's (?:my|the) week gone|"
                  r"(?:my )?week in hours|hours by area(?: this week)?|how did i spend (?:my|the|this) week)\??$")


def _mins(n: float) -> str:
    h, m = divmod(int(round(n)), 60)
    if not h:
        return f"{m} min"
    return f"{h} h" if not m else f"{h} h {m:02d}"


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _naive(d: datetime) -> datetime:
    return d.astimezone().replace(tzinfo=None) if d.tzinfo else d


def area_of(title: str) -> str | None:
    """Work or family for an event no mission claimed; None for everything else."""
    if FAMILY.search(title):
        return "Family"
    if WORK.search(title):
        return "Work"
    return None


class WeekWent:
    def __init__(self, db: Any, clock: Any, missionhours: Any, google: Any = None) -> None:
        self.db, self.clock, self.missionhours, self.google = db, clock, missionhours, google

    async def _events(self, start: datetime, end: datetime) -> list[dict[str, Any]] | None:
        g = self.google
        if g is None or getattr(g, "name", "") == "fixture":
            return None
        try:
            return list(await asyncio.wait_for(g.events(start, end), CAL_TIMEOUT_S) or [])
        except Exception:  # noqa: BLE001
            log.debug("weekwent: calendar read failed", exc_info=True)
            return None

    def _sleep(self, monday: date, today: date) -> dict[str, Any] | None:
        if self.db is None:
            return None
        try:
            rows = self.db.query(f"SELECT date, sleep_hours FROM health_daily WHERE date>=? AND date<=? AND "
                                 f"sleep_hours>=1 AND sleep_hours<=14 AND {REAL}", (monday.isoformat(), today.isoformat()))
            usual, _basis = usual_sleep(self.db, today)
        except Exception:  # noqa: BLE001
            log.debug("weekwent: sleep read failed", exc_info=True)
            return None
        if not rows:
            return None
        hours = sum(float(r["sleep_hours"]) for r in rows)
        nights = len(rows)
        out = {"area": "Sleep", "minutes": int(round(hours * 60)), "nights": nights, "usual_h": usual,
               "intended_min": int(round(usual * 60 * nights)) if usual else 0}
        return out

    async def week(self) -> dict[str, Any]:
        now = self.clock.now()
        monday = _monday(now.date())
        hours = await self.missionhours.week()
        rows: list[dict[str, Any]] = []
        missions = []
        for r in hours.get("missions", []):
            missions.append({"id": r["id"], "name": r.get("name", "")})
            rows.append({"area": AREA.get(str(r["id"]), str(r.get("name") or r["id"])), "mission": r["id"],
                         "minutes": int(r.get("minutes") or 0), "intended_min": int(r.get("planned_min") or 0)})
        start = datetime.combine(monday, datetime.min.time(), tzinfo=now.tzinfo)
        events = await self._events(start, now)
        extra = {"Work": 0, "Family": 0}
        for e in events or []:
            if e.get("all_day"):
                continue
            title = str(e.get("title") or "")
            if classify(title, missions) is not None:
                continue  # a mission already has it
            area = area_of(title)
            if area is None:
                continue
            try:
                s = _naive(datetime.fromisoformat(str(e.get("start")).replace("Z", "+00:00")))
                f = min(_naive(datetime.fromisoformat(str(e.get("end")).replace("Z", "+00:00"))), _naive(now))
            except ValueError:
                continue
            if f > s >= _naive(start):
                extra[area] += min(MAX_EVENT_MIN, int((f - s).total_seconds() // 60))
        for area, minutes in extra.items():
            rows.append({"area": area, "mission": None, "minutes": minutes, "intended_min": 0})
        sleep = self._sleep(monday, now.date())
        if sleep:
            rows.append({"area": "Sleep", "mission": None, "minutes": sleep["minutes"],
                         "intended_min": sleep["intended_min"], "nights": sleep["nights"], "usual_h": sleep["usual_h"]})
        for r in rows:
            r["line"] = self._line(r)
        awake = [r for r in rows if r["area"] != "Sleep"]
        awake.sort(key=lambda r: -r["minutes"])
        ordered = awake + [r for r in rows if r["area"] == "Sleep"]
        return {"week_of": monday.isoformat(), "calendar": events is not None, "areas": ordered,
                "say": self._say(ordered, events is not None)}

    @staticmethod
    def _line(r: dict[str, Any]) -> str:
        if r["area"] == "Sleep":
            base = f"Sleep {_mins(r['minutes'])} over {r['nights']} night{'s' if r['nights'] != 1 else ''}"
            if r.get("usual_h") and r["intended_min"]:
                diff = r["minutes"] - r["intended_min"]
                rel = "right on" if abs(diff) < 15 else (f"{_mins(abs(diff))} {'over' if diff > 0 else 'under'}")
                return base + f" ({rel} your usual {_mins(r['usual_h'] * 60)} a night)"
            return base
        if r["intended_min"]:
            return f"{r['area']} {_mins(r['minutes'])} of {_mins(r['intended_min'])} planned"
        return f"{r['area']} {_mins(r['minutes'])}"

    @staticmethod
    def _say(rows: list[dict[str, Any]], calendar: bool) -> str:
        shown = [r["line"] for r in rows if r["minutes"] or r["intended_min"]]
        if not shown:
            return "Nothing to count yet this week" + ("." if calendar else ": I couldn't read your real calendar.")
        out = "This week so far: " + "; ".join(shown) + "."
        if not calendar:
            out += " The calendar wasn't readable, so work and family aren't counted."
        return out

    async def answer(self, text: str) -> str | None:
        t = re.sub(r"\s+", " ", str(text or "").strip().lower().rstrip("!.?"))
        if not _ASK.match(t):
            return None
        return (await self.week())["say"]


def register_weekwent_tools(registry: Any, went: WeekWent) -> None:
    from ..skills.registry import Tool, obj_schema

    async def show(a: dict[str, Any], c: Any) -> Any:
        return await went.week()

    registry.register(Tool(
        "where_the_week_went", "the user's hours this week by area (campaign, coaching, home, training, work, family, "
                               "sleep) from the real calendar, focus blocks and Garmin sleep, against the week plan "
                               "and his usual night.", obj_schema({}), show, category="info", timeout_s=15))
