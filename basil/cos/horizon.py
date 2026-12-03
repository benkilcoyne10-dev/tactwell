"""The ninety-day horizon (BACKLOG "Ninety-day horizon"): missions and their milestones, key dates and trips across
the next 90 days, as lanes for one timeline on the Plan page.

* Missions: each live mission's deadline and the dated milestones it carries ("move-in day", "nomination papers
  due", "primary", "election"). A mission at risk or behind shows warm.
* Key dates: The user's list (deadlines, windows). One that's also a mission milestone shows once, on the mission
  ("Spring primary" and the school board mission's "primary" are the same day and the same thing).
* Trips: calendar events that read like travel (a flight number, "flight", "hotel", "check-in", the train), with
  street addresses taken out of the title.
"""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from typing import Any

from ..redact import strip_street_address
from .inbox import FLIGHT_CODE

log = logging.getLogger(__name__)

LANES = (("missions", "Missions"), ("dates", "Key dates"), ("trips", "Trips"))
_WORD = re.compile(r"[a-z]{4,}")
# stricter than the inbox's travel words: a weekly check-in, "train with Alex" or a dinner reservation is no trip
_TRIP = re.compile(r"\b(?:flights?|flying|fly (?:to|out|home|back)|boarding|itinerary|layover|airport|hotel|airbnb|"
                   r"amtrak|train to|road ?trip|trip)\b", re.I)


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _same(a: str, b: str) -> bool:
    """Two titles for one thing: they share a real word ("papers", "primary"), not just a date."""
    return bool(set(_WORD.findall(a.lower())) & set(_WORD.findall(b.lower())))


def _item(when: date, title: str, today: date, lane: str, tone: str = "", mission: str = "") -> dict[str, Any]:
    title = title.strip()
    return {"date": when.isoformat(), "title": title[:1].upper() + title[1:], "days_left": (when - today).days,
            "lane": lane, "tone": tone, **({"mission": mission} if mission else {})}


class Horizon:
    def __init__(self, missions: Any, keydates: Any, google: Any, clock: Any) -> None:
        self.missions, self.keydates, self.google, self.clock = missions, keydates, google, clock

    def _missions(self, today: date, end: date) -> list[dict[str, Any]]:
        try:
            rows = self.missions.board().get("missions", []) if self.missions is not None else []
        except Exception:  # noqa: BLE001 - a lane missing never blanks the horizon
            log.debug("horizon: missions unavailable", exc_info=True)
            rows = []
        out: list[dict[str, Any]] = []
        for m in rows:
            name = str(m.get("name") or "")
            tone = "warn" if m.get("status") in ("at_risk", "behind") else ""
            dates = m.get("dates") or []
            seen: set[date] = set()
            for d in dates if isinstance(dates, list) else [dates]:
                when = _day((d or {}).get("date")) if isinstance(d, dict) else None
                if when and today <= when <= end:
                    out.append(_item(when, str(d.get("what") or "milestone"), today, "missions", tone, name))
                    seen.add(when)
            deadline = _day(m.get("deadline"))
            if deadline and today <= deadline <= end and deadline not in seen:
                out.append(_item(deadline, f"{name} deadline", today, "missions", tone, name))
        return out

    def _dates(self, today: date, end: date, missions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        try:
            rows = self.keydates.upcoming((end - today).days) if self.keydates is not None else []
        except Exception:  # noqa: BLE001
            log.debug("horizon: key dates unavailable", exc_info=True)
            rows = []
        out = []
        for k in rows:
            when = _day(k.get("date"))
            title = str(k.get("title") or "")
            if when is None or not title:
                continue
            if any(m["date"] == when.isoformat() and _same(m["title"], title) for m in missions):
                continue  # already on the mission's lane
            near = (when - today).days <= max(7, int(k.get("warn_days") or 0))
            out.append(_item(when, title, today, "dates", "warn" if near else ""))
        return out

    async def _trips(self, today: date, end: date) -> list[dict[str, Any]] | None:
        if self.google is None or getattr(self.google, "name", "") == "fixture":
            return []
        now = self.clock.now()
        try:
            events = await self.google.events(now, now + timedelta(days=(end - today).days + 1))
        except Exception:  # noqa: BLE001 - no calendar: no trips lane, the rest still shows
            log.debug("horizon: calendar unavailable", exc_info=True)
            return None  # unread, which is not the same as no trips
        out: dict[tuple[str, str], dict[str, Any]] = {}
        for e in events:
            text = f"{e.get('title', '')} {e.get('location', '')}"
            when = _day(e.get("start"))
            if when is None or not (today <= when <= end) or not (_TRIP.search(text) or FLIGHT_CODE.search(text)):
                continue
            title = strip_street_address(str(e.get("title") or "Trip")).strip() or "Trip"
            out.setdefault((when.isoformat(), title.lower()), _item(when, title, today, "trips"))
        return list(out.values())

    async def lanes(self, days: int = 90) -> dict[str, Any]:
        today = self.clock.now().date()
        end = today + timedelta(days=days)
        missions = self._missions(today, end)
        found = {"missions": missions, "dates": self._dates(today, end, missions), "trips": await self._trips(today, end)}
        return {"today": today.isoformat(), "days": days, "count": sum(len(v or []) for v in found.values()),
                "lanes": [{"key": k, "label": label, "unread": found[k] is None,
                           "items": sorted(found[k] or [], key=lambda i: (i["date"], i["title"]))}
                          for k, label in LANES]}
