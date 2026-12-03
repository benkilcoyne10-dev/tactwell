"""Weekend preview: Friday from 3 PM until Saturday night, one card with the weekend at a glance.

Saturday and Sunday each get their plans (the real calendar only, never the fixture) and their forecast;
then what's due Monday morning (Fresh Start steps and key dates), and the one plan step that fits the biggest
free block of the weekend. Nothing generic: every line is something on the user's calendar, plan or forecast.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, time, timedelta
from typing import Any

log = logging.getLogger(__name__)

WAKING = (time(8, 0), time(21, 0))  # free time counts between these hours
# a flight books more than its own hours: at the airport two hours early, plus getting there
TRAVEL_LEAD = timedelta(hours=2, minutes=30)
_FLIGHT = re.compile(r"\bflights?\b|\b(?:AA|UA|DL|WN|AS|B6|F9|NK|G4|SY|HA)\s?\d{2,4}\b", re.I)


def busy_start(ev: dict[str, Any], start: datetime) -> datetime:
    """When an event really starts taking the user's time: a flight from when he has to leave for the airport."""
    return start - TRAVEL_LEAD if _FLIGHT.search(str(ev.get("title") or "")) else start
OPEN_FROM = (4, 15)  # Friday (weekday 4) from 3 PM
CLOSE_AT = (5, 21)  # until Saturday 9 PM


def _clock(moment: datetime | time) -> str:
    return moment.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def _parse(value: Any, tz: Any) -> datetime | None:
    text = str(value or "")
    if len(text) <= 10:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment.replace(tzinfo=tz) if moment.tzinfo is None else moment.astimezone(tz)


def free_blocks(day: date, events: list[dict[str, Any]], tz: Any, window: tuple[time, time] = WAKING,
                not_before: datetime | None = None) -> list[tuple[datetime, datetime]]:
    """Free stretches of ``window`` (waking hours by default) on ``day`` around its timed events, longest
    first; ``not_before`` cuts off what has already passed today."""
    start = datetime.combine(day, window[0], tzinfo=tz)
    end = datetime.combine(day, window[1], tzinfo=tz)
    if not_before is not None and not_before > start:
        start = not_before.replace(second=0, microsecond=0)
    if end <= start:
        return []
    busy = []
    for ev in events:
        s, f = _parse(ev.get("start"), tz), _parse(ev.get("end"), tz)
        if s is None or f is None or ev.get("all_day"):
            continue
        s, f = max(busy_start(ev, s), start), min(f, end)
        if f > s:
            busy.append((s, f))
    busy.sort()
    blocks, cursor = [], start
    for s, f in busy:
        if s > cursor:
            blocks.append((cursor, s))
        cursor = max(cursor, f)
    if end > cursor:
        blocks.append((cursor, end))
    return sorted(blocks, key=lambda b: b[1] - b[0], reverse=True)


class WeekendPreview:
    def __init__(self, clock: Any, google: Any = None, weather: Any = None, fresh: Any = None, keydates: Any = None) -> None:
        self.clock = clock
        self.google = google
        self.weather = weather
        self.fresh = fresh
        self.keydates = keydates

    def active(self, now: datetime) -> bool:
        wd, h = now.weekday(), now.hour
        return (wd == OPEN_FROM[0] and h >= OPEN_FROM[1]) or (wd == CLOSE_AT[0] and h < CLOSE_AT[1])

    async def preview(self, now: datetime | None = None) -> dict[str, Any] | None:
        now = now or self.clock.now()
        if not self.active(now):
            return None
        tz = now.tzinfo
        sat = now.date() + timedelta(days=(5 - now.weekday()) % 7)
        sun, mon = sat + timedelta(days=1), sat + timedelta(days=2)
        events: list[dict[str, Any]] = []
        if self.google is not None and getattr(self.google, "name", "") != "fixture":
            try:
                start = datetime.combine(sat, time(0, 0), tzinfo=tz)
                events = await self.google.events(start, start + timedelta(days=2))
            except Exception:  # noqa: BLE001
                log.debug("weekend events failed", exc_info=True)
        forecast: dict[str, dict[str, Any]] = {}
        if self.weather is not None:
            try:
                wx = await self.weather.get()
                if wx.get("available", True):
                    forecast = {str(d.get("date")): d for d in wx.get("days") or []}
            except Exception:  # noqa: BLE001
                log.debug("weekend weather failed", exc_info=True)
        days = []
        blocks: list[tuple[datetime, datetime]] = []
        for day in (sat, sun):
            todays = [e for e in events if self._on(e, day, tz)]
            items = []
            for e in sorted(todays, key=lambda e: str(e.get("start"))):
                s = _parse(e.get("start"), tz)
                items.append({"time": _clock(s) if s and not e.get("all_day") else "all day",
                              "title": str(e.get("title") or "").strip()[:80]})
            w = forecast.get(day.isoformat())
            weather = None
            if w and w.get("high_f") is not None:
                weather = {"high": round(w["high_f"]), "low": round(w.get("low_f") or w["high_f"]),
                           "label": str(w.get("label") or ""), "precip": w.get("precip_pct")}
            days.append({"date": day.isoformat(), "label": f"{day:%A}", "events": items, "weather": weather})
            if day >= now.date():  # time already gone isn't free
                blocks += free_blocks(day, todays, tz, not_before=now if day == now.date() else None)
        monday = self._monday(mon)
        fit = self._fit(blocks)
        if not any(d["events"] or d["weather"] for d in days) and not monday and not fit:
            return None
        return {"days": days, "monday": monday, "fit": fit}

    @staticmethod
    def _on(ev: dict[str, Any], day: date, tz: Any) -> bool:
        if ev.get("all_day"):  # Google's all-day end is exclusive
            s, f = str(ev.get("start") or "")[:10], str(ev.get("end") or "")[:10]
            if not s:
                return False
            return s <= day.isoformat() < f if f > s else s == day.isoformat()
        s, f = _parse(ev.get("start"), tz), _parse(ev.get("end"), tz)
        if s is None:
            return False
        f = f or s
        return s.date() <= day <= f.date() and not (f.date() == day and f.time() == time(0, 0) and s.date() < day)

    def _monday(self, mon: date) -> list[str]:
        out: list[str] = []
        if self.fresh is not None and getattr(self.fresh, "available", False):
            out += [i["title"] for i in self.fresh.open_items() if i.get("due") == mon.isoformat()]
        if self.keydates is not None:
            try:
                out += [k["title"] for k in self.keydates.all()
                        if k.get("date") == mon.isoformat() and not k.get("routine")]
            except Exception:  # noqa: BLE001
                log.debug("key dates failed", exc_info=True)
        return list(dict.fromkeys(out))[:4]

    def _fit(self, blocks: list[tuple[datetime, datetime]]) -> dict[str, Any] | None:
        if not blocks or self.fresh is None or not getattr(self.fresh, "available", False):
            return None
        start, end = max(blocks, key=lambda b: b[1] - b[0])
        minutes = int((end - start).total_seconds() // 60)
        if minutes < 45:
            return None
        step = next((i for i in self.fresh.open_items() if 0 < int(i.get("minutes") or 0) <= minutes), None)
        if step is None:
            return None
        out = {"day": f"{start:%A}", "from": _clock(start), "to": _clock(end), "minutes": minutes,
               "step": step["title"], "step_minutes": int(step["minutes"])}
        return {**out, **self._at_best(blocks, int(step["minutes"]))}

    def _at_best(self, blocks: list[tuple[datetime, datetime]], need: int) -> dict[str, Any]:
        """The energy map's deep-work stretch (set by the app as .energy), when the step fits a free part of it."""
        try:
            deep = self.energy.stretch("deep") if getattr(self, "energy", None) is not None else None
        except Exception:  # noqa: BLE001 - no map, the longest block
            log.debug("weekend: energy map failed", exc_info=True)
            return {}
        if not deep:
            return {}
        for s, e in sorted(blocks):
            lo = max(s, s.replace(hour=deep[0], minute=0))
            hi = min(e, s.replace(hour=deep[0], minute=0) + timedelta(hours=3))
            minutes = int((hi - lo).total_seconds() // 60)
            if minutes >= need:
                return {"day": f"{lo:%A}", "from": _clock(lo), "to": _clock(hi), "minutes": minutes, "best": deep[1]}
        return {}
