"""Leave-by from drive times the user teaches: "Basil, Northside High is 12 minutes away".

Basil saves the place and its drive time (no maps API: only what the user told him). A calendar event at a known place
(its name in the event's location or title) gets a "Leave by 4:48" chip on Today, with ten more minutes when the
forecast for that hour says snow or ice, and one spoken line at leave-by if the user's phone says he's home (never in
quiet hours). Saying it again updates the time; "forget Northside High" drops it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable

from ..integrations.weather import SNOW_IN

log = logging.getLogger(__name__)
KEY = "places.drive"
SAID_KEY = "places.leave_said"
SNOW_BUFFER = 10
LOOKAHEAD = timedelta(hours=4)
_TEACH = re.compile(r"^(?:the\s+)?(?P<place>[a-z0-9][\w '&.-]{1,40}?)\s+is\s+(?:about\s+|around\s+|roughly\s+|a\s+)*"
                    r"(?P<n>\d{1,3})\s*(?:-\s*)?min(?:ute)?s?(?:\s+drive)?(?:\s+away)?"
                    r"(?:\s+from\s+(?:here|home|the house))?$", re.I)
_TEACH2 = re.compile(r"^it(?:'s| is| takes)\s+(?:about\s+|around\s+)?(?P<n>\d{1,3})\s*min(?:ute)?s?\s+to\s+"
                     r"(?:get|drive)\s+to\s+(?:the\s+)?(?P<place>[\w '&.-]{2,40})$", re.I)
_FORGET = re.compile(r"^forget\s+(?:the\s+)?(?:drive (?:time )?to\s+)?(?P<place>[\w '&.-]{2,40})$", re.I)
_SNOWY = re.compile(r"snow|sleet|freezing|\bice\b|icy|flurr", re.I)
_NOT_PLACES = {"it", "that", "this", "there", "he", "she", "they", "the drive", "dinner", "lunch", "breakfast"}
_EVENT_WORDS = {"meeting", "call", "appointment", "appt", "flight", "class", "lecture", "session", "interview",
                "event", "practice", "game", "show", "movie", "party", "deadline", "timer", "alarm", "reminder",
                "break", "shift", "workout"}


def _norm(text: str) -> str:
    t = re.sub(r"^\s*(hey |ok |okay )?basil[, ]+", "", text.strip(), flags=re.I)
    return re.sub(r"\s+", " ", t).rstrip("?.! ")


def parse_teach(text: str) -> tuple[str, int] | None:
    t = _norm(text)
    m = _TEACH.match(t) or _TEACH2.match(t)
    if not m:
        return None
    place = re.sub(r"^my\s+", "", m.group("place").strip(" ."), flags=re.I)
    minutes = int(m.group("n"))
    from .morningplan import is_step

    if is_step(place) and not re.search(r"\b(?:away|drive|from)\b", t, re.I):
        return None  # "my run is 30 minutes" is how long it takes, not how far it is
    # "my meeting is 30 minutes away" is about time, not a drive: events are never places
    if not 1 <= minutes <= 240 or place.lower() in _NOT_PLACES or place.lower().split()[-1] in _EVENT_WORDS:
        return None
    return place, minutes


def _clock(moment: datetime) -> str:
    return moment.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def snowy(hour: dict[str, Any] | None) -> bool:
    """Is the forecast for this hour snow or ice (by its words, or freezing with a real chance of precip)?"""
    if not hour:
        return False
    if _SNOWY.search(f"{hour.get('label', '')} {hour.get('icon', '')}"):
        return True
    temp, chance = hour.get("temp_f"), hour.get("precip_pct")
    return temp is not None and chance is not None and float(temp) <= 33 and float(chance) >= 40


def snowed_in(nights: list[dict[str, Any]], leave: datetime) -> bool:
    """A morning departure after a night that dropped SNOW_IN+ inches: slow roads even once it has stopped."""
    night = (leave.date() - timedelta(days=1)).isoformat()
    return leave.hour < 12 and any(n.get("night_of") == night and (n.get("total_in") or 0) >= SNOW_IN for n in nights)


class LeaveBy:
    def __init__(self, db: Any, clock: Any, google: Any = None, weather: Any = None,
                 say: Callable[[str], Awaitable[Any]] | None = None, home: Callable[[], bool] | None = None,
                 quiet: Callable[[], bool] | None = None) -> None:
        self.db = db
        self.clock = clock
        self.google = google
        self.weather = weather
        self.say = say
        self.home = home
        self.quiet = quiet
        self._task: asyncio.Task[Any] | None = None

    # ------------------------------------------------------------------ places
    def places(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.db.get_setting(KEY, "{}") or "{}")
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    def teach(self, place: str, minutes: int) -> dict[str, Any]:
        places = self.places()
        places[place.lower()] = {"name": place, "minutes": int(minutes)}
        self.db.set_setting(KEY, json.dumps(places))
        return places[place.lower()]

    def forget(self, place: str) -> bool:
        places = self.places()
        gone = places.pop(place.lower().strip(), None)
        self.db.set_setting(KEY, json.dumps(places))
        return gone is not None

    async def answer(self, text: str) -> str | None:
        """'Northside High is 12 minutes away' / 'forget Northside High': answered instantly."""
        taught = parse_teach(text)
        if taught:
            place, minutes = taught
            self.teach(place, minutes)
            return f"Got it: {place} is {minutes} minutes away. When something on your calendar is there, I'll say when to leave."
        m = _FORGET.match(_norm(text))
        if m and m.group("place").lower() in self.places():
            self.forget(m.group("place"))
            return f"Forgotten: the drive to {m.group('place')}."
        return None

    # ------------------------------------------------------------------ the next departure
    async def forecast(self) -> dict[str, Any]:
        if self.weather is None:
            return {}
        try:
            return dict(await self.weather.get())
        except Exception:  # noqa: BLE001
            return {}

    def place_for(self, event: dict[str, Any]) -> dict[str, Any] | None:
        """The taught place named in the event's location or title (the longest name wins)."""
        where = f"{event.get('location') or ''} {event.get('title') or ''}".lower()
        return next((p for k, p in sorted(self.places().items(), key=lambda kv: -len(kv[0])) if k in where), None)

    def departure(self, event: dict[str, Any], start: datetime,
                  forecast: dict[str, Any]) -> tuple[datetime, dict[str, Any], bool] | None:
        """(leave time, taught place, snow) for an event at a known place, else None."""
        place = self.place_for(event)
        if place is None:
            return None
        leave = start - timedelta(minutes=place["minutes"])
        hours, nights = forecast.get("hours") or [], forecast.get("snow_nights") or []
        hour = next((h for h in hours if str(h.get("time", ""))[:13] == leave.strftime("%Y-%m-%dT%H")), None)
        snow = snowy(hour) or snowed_in(nights, leave)
        return (leave - timedelta(minutes=SNOW_BUFFER) if snow else leave), place, snow

    async def upcoming(self) -> list[dict[str, Any]]:
        if not self.places() or self.google is None or getattr(self.google, "name", "") == "fixture":
            return []
        now = self.clock.now()
        try:
            events = await self.google.events(now, now + LOOKAHEAD)
        except Exception:  # noqa: BLE001
            log.debug("leave-by: calendar read failed", exc_info=True)
            return []
        forecast = await self.forecast()
        out = []
        for ev in events:
            if ev.get("all_day"):
                continue
            try:
                start = datetime.fromisoformat(str(ev["start"]).replace("Z", "+00:00")).astimezone(now.tzinfo)
            except (KeyError, ValueError):
                continue
            found = self.departure(ev, start, forecast)
            if found is None:
                continue
            leave, place, snow = found
            if leave < now - timedelta(minutes=10):
                continue  # long past leave-by: it's under way or he's late, and a chip won't help now
            out.append({"key": f"{ev.get('id', ev.get('title'))}:{start:%Y%m%d%H%M}", "event": ev.get("title") or "",
                        "place": place["name"], "minutes": place["minutes"], "snow": snow,
                        "leave_by": _clock(leave), "leave_iso": leave.isoformat(), "starts": _clock(start),
                        "in_min": int((leave - now).total_seconds() // 60)})
        return sorted(out, key=lambda o: o["leave_iso"])

    async def tick(self) -> str:
        """At leave-by, one spoken line if the user's home (never twice for the same event, never in quiet hours)."""
        if self.say is None:
            return ""
        now = self.clock.now()
        try:
            said = list(json.loads(self.db.get_setting(SAID_KEY, "[]") or "[]"))
        except json.JSONDecodeError:
            said = []
        for item in await self.upcoming():
            leave = datetime.fromisoformat(item["leave_iso"])
            if item["key"] in said or not (leave <= now < leave + timedelta(minutes=5)):
                continue
            # oldest first: a sorted list would trim by event id and could drop this one, so it's said every tick
            said = [k for k in said if k != item["key"]][-49:] + [item["key"]]
            self.db.set_setting(SAID_KEY, json.dumps(said))
            if (self.home is not None and not self.home()) or (self.quiet is not None and self.quiet()):
                return ""
            line = (f"Time to leave for {item['event']}: {item['place']} is {item['minutes']} minutes away"
                    + (", and there's snow in the forecast, so I gave you ten more." if item["snow"] else "."))
            await self.say(line)
            return line
        return ""

    def start(self, interval: float = 60.0) -> None:
        async def loop() -> None:
            while True:
                try:
                    await self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("leave-by tick failed")
                await asyncio.sleep(interval)

        self._task = asyncio.get_running_loop().create_task(loop(), name="leave-by")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
