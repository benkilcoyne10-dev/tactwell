"""Heads-up: what Basil notices before you ask. JARVIS-style anticipation.

Every few minutes Basil looks at the local forecast, the calendar, recovery and the Fresh Start plan
and picks out what's worth knowing *before* it matters: snow or ice coming before a drive, an event
about to start somewhere, a flight tomorrow, a low-recovery day, a plan step about to be due.

* ``items()`` feeds the Today screen (a few short chips, most pressing first).
* Urgent ones are said once, through the notifier, so quiet hours still apply and nothing repeats.
* Rule-based and offline: no model call, no cost, nothing made up. Simulator data never counts.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any

from ..integrations.airports import FLIGHT_RE
from ..integrations.weather import NIGHT_FROM, SNOW_IN
from .leaveby import SNOW_BUFFER

log = logging.getLogger(__name__)

FLIGHT = FLIGHT_RE
CODE = re.compile(r"\b([A-Z]{2})\s?(\d{3,4})\b")
SLICK = ("snow", "freezing", "sleet", "ice", "hail", "thunder")


def _clock(moment: datetime) -> str:
    """12:16 AM, 8 AM (no :00), 5:33 PM."""
    return moment.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
OUTDOOR = re.compile(r"\b(practice|game|run|running|hike|walk|ride|bike|golf|field|park|outdoors?|yard|"
                     r"tailgate|market|parade|ski|sledding)\b", re.IGNORECASE)
PLAN_WIND_MPH = 25  # wind worth knowing about for something outdoors
VIRTUAL = re.compile(r"zoom|meet\.google|teams|webex|https?://|\bonline\b|\bvirtual\b|\bphone\b|\bcall\b", re.IGNORECASE)
AIRPORT_LEAD = timedelta(hours=2)  # domestic: at the airport two hours before departure
_ANNOUNCED = "headsup.announced"
_FILLER = {"the", "and", "that", "this", "one", "for", "about", "you", "your", "tell", "with", "from", "thing",
           "stop", "snooze", "mute", "alert", "line"}


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in _FILLER}


def _hits(which: str, item: dict[str, Any]) -> int:
    """How many of the user's words are whole words of this heads-up ("the" is not inside "weather")."""
    return len(_words(which) & _words(f"{item.get('kind', '')} {item.get('text', '')}"))


_LAST_SAID = "headsup.last"  # the line "why did you tell me that?" is about
MAX_PER_TICK = 3  # urgent lines one pass may raise (quiet by default); the rest wait for the next pass
_SNOOZED = "headsup.snoozed"
SNOOZE_SPANS = ("1h", "tonight", "tomorrow", "monday", "home", "at")
HOME_CAP = timedelta(hours=24)  # "when I'm home" gives up after a day, so nothing hides forever
SOURCE_S = 4.0  # each heads-up source's limit: a cold calendar read takes ~1.7 s; a dead line no longer costs them all
AT_CAP = timedelta(days=8)
LAND_PAD = timedelta(minutes=30)  # "after you land": half an hour to get off the plane
FREEZE_F = 0  # a hard freeze on its own
FREEZE_WIND_F, FREEZE_WIND_MPH = 10, 15  # or near it with wind pulling heat out of a garage
SNOW_CLEAR_MIN = ((4.0, 30), (8.0, 45), (12.0, 60), (float("inf"), 90))  # (under N inches, minutes to shovel)
_DAY_TAIL = re.compile(r"(:\d{4}-\d{2}-\d{2}|:-?\d+)+$")


def snooze_family(key: str) -> str:
    """A heads-up's identity across days: 'plan:jf:2026-11-27' and 'plan:jf:2026-11-28' are one item, so a
    snooze until tomorrow morning still holds after midnight. Only a trailing day or countdown is dropped."""
    return _DAY_TAIL.sub("", str(key or "")) or str(key or "")


def snooze_until(span: str, now: datetime) -> datetime:
    """'1h' → an hour from now; 'tonight' → 6 PM (9 PM if it's already evening, tomorrow 7 AM if it's late);
    'tomorrow' → 7 AM tomorrow."""
    morning = (now + timedelta(days=1)).replace(hour=7, minute=0, second=0, microsecond=0)
    if span == "1h":
        return now + timedelta(hours=1)
    if span == "tonight":
        for hour in (18, 21):
            at = now.replace(hour=hour, minute=0, second=0, microsecond=0)
            if at - now >= timedelta(minutes=30):
                return at
        return morning
    if span == "tomorrow":
        return morning
    if span == "monday":
        ahead = (7 - now.weekday()) % 7 or 7
        return (now + timedelta(days=ahead)).replace(hour=9, minute=0, second=0, microsecond=0)
    if span == "home":
        return now + HOME_CAP
    raise ValueError(f"snooze for one of: {', '.join(SNOOZE_SPANS)}")


def _when(moment: datetime, now: datetime) -> str:
    """'at 2 PM', 'tomorrow at 5:33 PM', 'Saturday at 9 AM'."""
    clock = moment.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
    days = (moment.date() - now.date()).days
    if days == 0:
        return f"at {clock}"
    if days == 1:
        return f"tomorrow at {clock}"
    return f"{moment.strftime('%A')} at {clock}"


def _minutes(delta: timedelta) -> str:
    mins = max(1, round(delta.total_seconds() / 60))
    return f"{mins} min" if mins < 60 else f"{mins // 60}h {mins % 60:02d}m"


class HeadsUp:
    def __init__(self, clock: Any, db: Any, weather: Any = None, google: Any = None, health: Any = None,
                 fresh: Any = None, notifier: Any = None, simulated: bool = False) -> None:
        self.clock = clock
        self.db = db
        self.weather = weather
        self.google = google
        # more tiles from other parts of Basil (Bluetooth batteries): (now) -> list of items, each failing on its own
        self.extras: list[Any] = []
        self.health = health
        self.fresh = fresh
        self.notifier = notifier
        self.simulated = simulated
        self.evening_time = "20:30"  # when to say tomorrow's look-ahead; "" turns it off
        self.airport_weather_factory: Any = None  # tests: code -> object with async get()
        self.home_place = ""  # named in the evening forecast, so it's clear whose weather it is
        self.keydates: Any = None  # deadlines Basil counts down (set by the app)
        self.people: Any = None  # birthdays this week, stay-in-touch rhythms the user set (set by the app)
        self.packages: Any = None  # what's on its way, from shipping emails (set by the app)
        self.is_client: Any = None  # event -> True for a coaching client's session (set by the app)
        self.courses: Any = None  # Brightspace due dates (set by the app when the feed is configured)
        self.coursework: Any = None  # assignment sizes and start-by days (set by the app)
        self.maintenance: Any = None  # house jobs counted from when the user last did them (set by the app)
        self.inactivity: Any = None  # the plan gone quiet 3+ days during a crunch (set by the app)
        self.leaveby: Any = None  # taught drive times, so a snowy morning's line carries the leave-by (set by the app)
        self.morningplan: Any = None  # the evening look-ahead counts an early start back to wake-up (set by the app)
        self.anniversaries: Any = None  # a month together, a month at Maple Ave (set by the app)
        self.taxdocs: Any = None  # tax forms that haven't arrived by their send-by date (set by the app)
        self.programradar: Any = None  # new veteran-entrepreneur programs this week (set by the app)
        self.giftradar: Any = None  # order-by dates for birthday gifts, from the user's delivery times (set by the app)
        self.trials: Any = None  # coaching trial touchpoints due today (set by the app)
        self.presence: Any = None  # phone home/away, for "snooze until I'm home" (set by the app)
        self.usps: Any = None  # USPS Informed Delivery: mail arriving today (set by the app)
        self.learning: Any = None  # where a mute is kept as a rule in the user's words (set by the app)
        self._task: asyncio.Task[Any] | None = None

    # ---------------------------------------------------------------- signals
    async def _weather(self, now: datetime) -> list[dict[str, Any]]:
        if self.weather is None or not getattr(self.weather, "enabled", False):
            return []
        w = await self.weather.get()
        if not w.get("available"):
            return []
        out: list[dict[str, Any]] = []
        for h in w.get("hours") or []:
            label = str(h.get("label") or "").lower()
            if any(word in label for word in SLICK):
                at = datetime.fromisoformat(str(h["time"])).replace(tzinfo=now.tzinfo)
                pct = h.get("precip_pct")
                soon = at - now <= timedelta(hours=3)
                text = f"{h['label']} {('now' if at <= now else _when(at, now))}" + (f", {pct}% chance" if pct else "")
                out.append({"key": f"wx:{label}:{at:%Y-%m-%d}", "kind": "weather", "icon": h.get("icon") or "snow",
                            "text": text, "tone": "warn", "rank": 1 if soon else 4, "urgent": soon,
                            "say": f"Heads up: {h['label'].lower()} {'now' if at <= now else _when(at, now)}"
                                   + (f", about a {pct} percent chance" if pct else "") + ". Roads may be slick."})
                break
        cur = w.get("now") or {}
        feels = cur.get("feels_f")
        if feels is not None and feels <= 10:
            out.append({"key": f"wx:cold:{now:%Y-%m-%d}", "kind": "weather", "icon": "cloud", "tone": "warn",
                        "text": f"Bitter cold, feels like {round(feels)}°", "rank": 3, "urgent": False})
        wind = cur.get("wind_mph")
        if wind is not None and wind >= 20:
            out.append({"key": f"wx:wind:{now:%Y-%m-%d}", "kind": "weather", "icon": "wind",
                        "text": f"{round(wind)} mph wind", "rank": 5, "urgent": False})
        return out

    async def _calendar(self, now: datetime) -> list[dict[str, Any]]:
        if self.google is None:
            return []
        from ..integrations.google import dedupe_events

        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        events = dedupe_events(await self.google.events(start, start + timedelta(days=2)))
        out: list[dict[str, Any]] = []
        flights_seen = False
        for ev in events:
            if ev.get("all_day"):
                continue
            try:
                begins = datetime.fromisoformat(str(ev["start"]))
            except (KeyError, ValueError):
                continue
            if begins.tzinfo is None:
                begins = begins.replace(tzinfo=now.tzinfo)
            until = begins - now
            if until < timedelta(minutes=-5) or until > timedelta(hours=36):
                continue
            title = str(ev.get("title") or "Event")
            where = str(ev.get("location") or "").strip()
            if FLIGHT.search(title) and not flights_seen:
                flights_seen = True
                code = CODE.search(title)
                name = f"{code.group(1)} {code.group(2)}" if code else "Flight"
                # be at the airport two hours before a domestic flight; nag when that's under 3 hours away
                at_airport = begins - AIRPORT_LEAD
                urgent = at_airport - now <= timedelta(hours=1, minutes=30)
                by = at_airport.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
                out.append({"key": f"cal:flight:{ev.get('id') or title}:{begins:%Y-%m-%d}", "kind": "flight",
                            "icon": "send", "text": f"{name} {_when(begins, now)} · airport by {by}",
                            "short": f"{name} {_when(begins, now)}" + (f" from {where}" if where else ""),
                            "detail": where, "rank": 0 if urgent else 2, "urgent": urgent, "ends": begins.isoformat(),
                            "say": f"Heads up: {name} leaves {_when(begins, now)}" + (f" from {where}" if where else "")
                                   + f". Aim to be at the airport by {by}."})
                continue
            if until <= timedelta(minutes=45):
                lead = "now" if until <= timedelta(0) else f"in {_minutes(until)}"
                out.append({"key": f"cal:soon:{ev.get('id') or title}:{begins:%Y-%m-%dT%H:%M}", "kind": "event",
                            "icon": "calendar", "text": f"{title} {lead}" + (f" · {where}" if where else ""),
                            "rank": 0, "urgent": until > timedelta(0),
                            "say": f"Heads up: {title} starts {lead}" + (f", at {where}" if where else "") + "."})
        return out

    async def _plans_weather(self, now: datetime) -> list[dict[str, Any]]:
        """Rain or snow lined up with an event in the next 12 h that's outdoors (practice, a run, the park) or
        means a drive (it has a place). One line per affected event, and only when it's likely: rain alone
        doesn't matter for a drive, and under a 40% chance nothing is said."""
        if self.weather is None or not getattr(self.weather, "enabled", False) or self.google is None:
            return []
        w = await self.weather.get()
        if not w.get("available"):
            return []
        hours = {str(h.get("time", ""))[:13]: h for h in w.get("hours") or []}
        from ..integrations.google import dedupe_events

        out: list[dict[str, Any]] = []
        for ev in dedupe_events(await self.google.events(now, now + timedelta(hours=12))):
            title = str(ev.get("title") or "")
            where = str(ev.get("location") or "").strip()
            if ev.get("all_day") or FLIGHT.search(title):
                continue
            outdoor = bool(OUTDOOR.search(f"{title} {where}"))
            driving = bool(where) and not VIRTUAL.search(where)
            if not (outdoor or driving):
                continue
            try:
                begins = datetime.fromisoformat(str(ev["start"]))
            except (KeyError, ValueError):
                continue
            begins = begins if begins.tzinfo else begins.replace(tzinfo=now.tzinfo)
            if begins < now - timedelta(minutes=15):
                continue
            hour = hours.get(begins.astimezone(now.tzinfo).strftime("%Y-%m-%dT%H"))
            if not hour:
                continue
            label = str(hour.get("label") or "")
            low = label.lower()
            wet = any(word in low for word in (*SLICK, "rain", "shower", "drizzle", "storm"))
            matters = any(word in low for word in SLICK) or (outdoor and wet)
            pct = hour.get("precip_pct")
            wind = hour.get("wind_mph")
            windy = outdoor and isinstance(wind, (int, float)) and wind >= PLAN_WIND_MPH
            if (not matters or (pct is not None and pct < 40)) and not windy:
                continue
            clock = begins.astimezone(now.tzinfo).strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
            leg = f"during {title}" if outdoor else f"on the drive to {title}"
            try:  # the morning card drops the line when the drive has started or the outdoor plan is over
                ends = datetime.fromisoformat(str(ev["end"])) if outdoor else begins
            except (KeyError, ValueError):
                ends = begins
            ends = ends if ends.tzinfo else ends.replace(tzinfo=now.tzinfo)
            if windy and not (matters and (pct is None or pct >= 40)):
                out.append({"key": f"wx:plan:{ev.get('id') or title}:{begins:%Y-%m-%d}", "kind": "weather",
                            "icon": "wind", "tone": "warn", "urgent": False, "rank": 3, "ends": ends.isoformat(),
                            "text": f"{round(wind)} mph wind at {clock} {leg}",
                            "short": f"{round(wind)} mph wind at {clock} {leg}"})
                continue
            out.append({"key": f"wx:plan:{ev.get('id') or title}:{begins:%Y-%m-%d}", "kind": "weather",
                        "icon": hour.get("icon") or "rain", "tone": "warn", "urgent": False, "rank": 3,
                        "ends": ends.isoformat(),
                        "text": f"{label} at {clock} {leg}" + (f" ({pct}%)" if pct else ""),
                        "short": f"{low} at {clock} {leg}"})
        return out

    async def _route_weather(self, now: datetime) -> list[dict[str, Any]]:
        """Weather at each airport on a trip in the next 36 h, at the hour you're there: something the user can't
        see at a glance and that predicts delays. Silent when the route looks fine."""
        if self.google is None:
            return []
        from ..integrations import airports
        from ..integrations.google import dedupe_events

        start = now - timedelta(hours=1)
        events = dedupe_events(await self.google.events(start, now + timedelta(hours=36)))
        stops: list[tuple[str, datetime, str]] = []  # (airport, when, "departure"/"landing")
        for ev in events:
            title = str(ev.get("title") or "")
            if ev.get("all_day") or not FLIGHT.search(title):
                continue
            origin, dest = airports.legs(title, str(ev.get("location") or ""))
            dep, arr = datetime.fromisoformat(str(ev["start"])), datetime.fromisoformat(str(ev.get("end") or ev["start"]))
            if origin and dep > now:
                stops.append((origin, dep, "departure"))
            if dest and arr > now and arr > dep:
                stops.append((dest, arr, "landing"))
        out: list[dict[str, Any]] = []
        risky = (*SLICK, "heavy rain", "fog", "storm")
        for code, when, what in stops:
            forecast = await self._airport_weather(code)
            local = when.astimezone(now.tzinfo).strftime("%Y-%m-%dT%H:00")
            hour = next((h for h in forecast.get("hours") or [] if str(h.get("time", ""))[:16] == local), None)
            if not hour:
                continue
            label = str(hour.get("label") or "")
            if not any(w in label.lower() for w in risky):
                continue
            name = airports.AIRPORTS[code][0]
            clock = when.astimezone(now.tzinfo).strftime("%I:%M %p").lstrip("0")
            pct = hour.get("precip_pct")
            out.append({"key": f"wx:{code}:{local}", "kind": "route_weather", "icon": hour.get("icon") or "cloud",
                        "tone": "warn", "urgent": False, "rank": 1, "ends": when.isoformat(),
                        "text": f"{label} at {name} around your {clock} {what}" + (f" ({pct}%)" if pct else ""),
                        "short": f"{label.lower()} at {name} around your {clock} {what}"})
        return out

    async def _airport_weather(self, code: str) -> dict[str, Any]:
        cache = self.__dict__.setdefault("_airport_wx", {})
        if code not in cache:
            from ..integrations import airports
            from ..integrations.weather import Weather

            if self.airport_weather_factory is not None:
                cache[code] = self.airport_weather_factory(code)
            else:
                _name, lat, lon, _w = airports.AIRPORTS[code]
                tz = str(getattr(self.clock.now().tzinfo, "key", "") or "auto")  # hours in home time, like flights
                cache[code] = Weather(str(lat), str(lon), tz, hours=48)
        return await cache[code].get()

    def _deadlines(self, now: datetime) -> list[dict[str, Any]]:
        """Key dates inside their warning window, as countdown chips. A timed deadline is said once the day
        before and once on the day."""
        if self.keydates is None:
            return []
        from .keydates import countdown_text

        out = []
        for item in self.keydates.upcoming(90):
            left = item["days_left"]
            if left > item["warn_days"]:
                continue
            text = countdown_text(item)
            urgent = bool(item.get("time")) and left <= 1
            out.append({"key": f"date:{item['date']}:{item['title']}:{left}", "kind": "deadline", "icon": "calendar",
                        "tone": "warn" if left <= 3 else "", "text": text, "short": text, "urgent": urgent,
                        "rank": 0 if left <= 1 else 2 if left <= 7 else 5,
                        "say": f"Heads up: {text}."})
        return out

    def _people(self, now: datetime) -> list[dict[str, Any]]:
        """A birthday inside a week (with the gift ideas the user mentioned) and lapsed stay-in-touch rhythms he set."""
        if self.people is None:
            return []
        out = []
        for item in self.people.attention():
            short = item["text"].split(". ")[0].rstrip(".")
            warm = item["kind"] in ("birthday", "moment")
            row = {"key": item["key"], "kind": item["kind"], "icon": "spark" if warm else "send",
                   "tone": "glow" if warm else "", "text": item["text"].rstrip("."), "short": short, "urgent": False,
                   "rank": item["rank"] + 1}
            if item["kind"] != "moment":  # someone's surgery or interview is never read out unasked
                row["say"] = f"Heads up: {item['text']}"
            out.append(row)
        if self.giftradar is not None:
            try:  # the last day a shipped gift still makes it
                out += self.giftradar.heads_up()
            except Exception:  # noqa: BLE001
                log.debug("gift radar failed", exc_info=True)
        slept = getattr(self, "sinceslept", None)
        if slept is not None:
            slept.tick()  # the 10 PM mission baseline for the morning's "since you slept" band (silent, no line)
        clog = getattr(self, "captainslog", None)
        if clog is not None:
            clog.tick()  # the day's captain's log, written once at 10 PM (silent, no line)
        nightshift = getattr(self, "nightshift", None)
        if nightshift is not None:
            try:  # what the night shift finished, waiting in the workspace
                out += nightshift.heads_up()
            except Exception:  # noqa: BLE001
                log.debug("night shift failed", exc_info=True)
        if self.programradar is not None:
            try:  # a new veteran-entrepreneur program this week, from the weekly page check
                out += self.programradar.heads_up()
            except Exception:  # noqa: BLE001
                log.debug("program radar failed", exc_info=True)
        return out

    # ---------------------------------------------------------------- conflict radar
    async def conflicts(self, day: Any) -> list[dict[str, Any]]:
        """The clashes on one day: overlapping events, an event during a flight, a tight connection, a deadline
        on a travel day. Deadlines come from key dates and Fresh Start steps due that day."""
        if self.google is None:
            return []
        from ..integrations.google import dedupe_events
        from .conflicts import find_conflicts, split_calendar

        tz = self.clock.now().tzinfo
        start = datetime.combine(day, datetime.min.time(), tzinfo=tz)
        # from the evening before, so a red-eye that lands this morning still counts as a leg today
        raw = dedupe_events(await self.google.events(start - timedelta(hours=12), start + timedelta(days=1)))
        events, flights = split_calendar(raw, tz, lambda t: bool(FLIGHT.search(t)))
        deadlines: list[dict[str, Any]] = []
        if self.keydates is not None:
            for item in self.keydates.upcoming(30):
                if str(item.get("date")) == day.isoformat():
                    deadlines.append({"title": item["title"], "date": day, "time": item.get("time") or ""})
        if self.fresh is not None and getattr(self.fresh, "available", False):
            offset = (day - self.clock.now().date()).days
            deadlines += [{"title": i["title"], "date": day} for i in self.fresh.open_items()[:6]
                          if i.get("days_left") == offset]
        return find_conflicts(day, events, flights, deadlines)

    async def _conflicts(self, now: datetime) -> list[dict[str, Any]]:
        """Today's clashes still ahead, and tomorrow's (flagged the day before), as chips."""
        out: list[dict[str, Any]] = []
        for offset in (0, 1):
            day = (now + timedelta(days=offset)).date()
            for c in await self.conflicts(day):
                if c["at"] <= now:
                    continue
                lead = "Tomorrow: " if offset else ""
                soon = c["at"] - now <= timedelta(hours=3)
                out.append({"key": f"conflict:{day}:{c['kind']}:{'|'.join(c['items'])}", "kind": "conflict",
                            "icon": "calendar", "tone": "warn", "text": lead + c["text"].rstrip("."),
                            "short": lead + c["text"].rstrip("."), "rank": 1, "urgent": bool(offset == 0 and soon),
                            "say": "Heads up, a clash: " + c["text"], "ends": c["at"].isoformat()})
        return out

    def _recovery(self, now: datetime) -> list[dict[str, Any]]:
        if self.health is None:
            return []
        s = self.health.summary(now.date())
        if s.get("demo"):
            return []  # the simulator's samples are never the user's body
        readiness = s.get("readiness") or {}
        score = readiness.get("score")
        latest = s.get("latest") or {}
        if score is None or score >= 55:
            return []
        # the numbers and the reasons, not just advice: what his watch says that he hasn't looked at
        reasons = [str(r) for r in readiness.get("reasons") or [] if r][:2]
        battery = latest.get("body_battery")
        if not reasons and battery is not None and battery < 35:
            reasons = [f"body battery {round(battery)}"]
        text = f"Go easy today: readiness {round(score)}" + (f" · {', '.join(reasons)}" if reasons else "")
        return [{"key": f"health:low:{now:%Y-%m-%d}", "kind": "health", "icon": "health", "tone": "warn",
                 "text": text, "score": score, "rank": 3, "urgent": False}]

    async def _training(self, now: datetime) -> list[dict[str, Any]]:
        """A low-readiness day with a heavy session of his own today: the lighter version of that session."""
        if self.health is None or self.google is None or getattr(self.google, "name", "") == "fixture":
            return []
        from .training import swap_suggestion

        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        events = await self.google.events(start, start + timedelta(days=1))
        swap = swap_suggestion(self.health.summary(now.date()), events, now, self.is_client)
        return [swap] if swap else []

    def _maintenance(self, now: datetime) -> list[dict[str, Any]]:
        if self.maintenance is None:
            return []
        from .maintenance import heads_up_items

        return heads_up_items(self.maintenance.jobs(), now.date())

    async def _freeze(self, now: datetime) -> list[dict[str, Any]]:
        """A hard freeze in the next two nights (low at or below 0°F, or 10°F with 15+ mph wind), once the user has a
        house: which night and how cold, since that's when a garage line or an outside spigot freezes."""
        if self.weather is None or not getattr(self.weather, "enabled", False):
            return []
        moved = self.fresh.snapshot().get("moved_in") if self.fresh is not None and hasattr(self.fresh, "snapshot") \
            else ""
        if not moved or now.date() < datetime.fromisoformat(str(moved)[:10]).date():
            return []  # no house of his own yet: nothing of his to freeze
        w = await self.weather.get()
        if not w.get("available"):
            return []
        for d in w.get("cold_nights") or []:
            low, wind = d.get("low_f"), d.get("wind_mph")
            if low is None:
                continue
            hard = low <= FREEZE_F or (low <= FREEZE_WIND_F and (wind or 0) >= FREEZE_WIND_MPH)
            if not hard:
                continue
            day = datetime.fromisoformat(str(d["night_of"])).date()
            offset = (day - now.date()).days
            if offset < -1:
                continue
            night = "before 10 this morning" if offset < 0 else "tonight" if offset == 0 else "tomorrow night" if offset == 1 else f"{day:%A} night"
            text = (f"Hard freeze {night}: low {round(low)}°F" + (f", wind to {round(wind)} mph" if wind else "") +
                    ", cold enough to freeze an uninsulated garage line or an outside spigot")
            return [{"key": f"freeze:{day.isoformat()}", "kind": "weather", "icon": "snow", "tone": "warn",
                     "text": text, "short": f"Hard freeze {night}: {round(low)}°F", "rank": 3, "urgent": False}]
        return []

    async def _snow(self, now: datetime) -> list[dict[str, Any]]:
        """Enough snow overnight to bury the drive (SNOW_IN+ inches between 6 PM and 10 AM), once the user has a house:
        how much, when it starts and stops, and how long to clear it before his first morning commitment, with a
        start-by time (and, for a place whose drive Basil knows, the earlier leave-by). Said from noon the day
        before until the morning it matters."""
        if self.weather is None or not getattr(self.weather, "enabled", False):
            return []
        moved = self.fresh.snapshot().get("moved_in") if self.fresh is not None and hasattr(self.fresh, "snapshot") \
            else ""
        if not moved or now.date() < datetime.fromisoformat(str(moved)[:10]).date():
            return []  # no driveway of his own yet
        w = await self.weather.get()
        if not w.get("available"):
            return []
        night = next((n for n in w.get("snow_nights") or [] if (n.get("total_in") or 0) >= SNOW_IN), None)
        if night is None:
            return []
        base = datetime.fromisoformat(str(night["night_of"])[:10]).replace(tzinfo=now.tzinfo)
        evening, morning = base.replace(hour=18), base + timedelta(days=1)  # 6 PM, then the next midnight
        if not (evening - timedelta(hours=6) <= now < morning + timedelta(hours=10)):
            return []  # too far ahead to act on, or the morning has passed
        inches = float(night["total_in"])
        clear = SNOW_CLEAR_MIN[-1][1]
        for limit, minutes in SNOW_CLEAR_MIN:
            if inches < limit:
                clear = minutes
                break
        first = await self._first_morning(morning, now)
        stops = datetime.fromisoformat(str(night["last"])).replace(tzinfo=now.tzinfo) + timedelta(hours=1) \
            if night.get("last") else None
        amount = f"{inches:g}\" of snow"
        when = "tonight" if now < evening and now.date() == evening.date() else \
            "overnight" if now < morning.replace(hour=5) else "this morning"
        starts = datetime.fromisoformat(str(night["first"])) if night.get("first") else None
        ends = ""
        if stops is not None:
            ends = f", ending around {stops.strftime('%I %p').lstrip('0')}"
            if starts is not None and starts.hour != NIGHT_FROM:  # at 6 PM it may have been falling for hours
                ends = f", from about {starts.strftime('%I %p').lstrip('0')} to {stops.strftime('%I %p').lstrip('0')}"
        head = f"{amount} {when}{ends}"
        if first is not None:
            begins, title, event = first
            place = self.leaveby.place_for(event) if self.leaveby is not None else None
            leave = begins - timedelta(minutes=place["minutes"] + SNOW_BUFFER) if place else None
            start_by = (leave or begins) - timedelta(minutes=clear)
            if start_by <= now:
                return []  # too late to plan around; the slick-roads chip already covers it
            clock, by, go = (t.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ") if t else ""
                             for t in (begins, start_by, leave))
            still = stops is not None and stops > (leave or begins)
            if leave:
                plan = (f"leave by {go} for {title} at {clock} ({SNOW_BUFFER} min early for the snow), with "
                        f"{clear} min to clear the drive first (start by {by})")
            else:
                plan = f"plan {clear} min to clear the drive before {title} at {clock} (start by {by})"
            plan += ", and it's still falling then" if still else ""
        else:
            plan = f"plan {clear} min to clear the drive in the morning"
        text = f"{head}: {plan}"
        return [{"key": f"snow:{night['night_of']}", "kind": "weather", "icon": "snow", "tone": "warn",
                 "text": text, "short": f"{amount} {when}: {clear} min of shoveling", "rank": 2, "urgent": False,
                 "say": f"Heads up: {text[0].upper()}{text[1:]}.".replace('"', " inches")}]

    async def _first_morning(self, morning: datetime, now: datetime) -> tuple[datetime, str, dict[str, Any]] | None:
        """The first timed thing between 5 AM and noon on ``morning``'s date, real calendars only."""
        if self.google is None:
            return None
        from ..integrations.google import dedupe_events

        lo, hi = morning.replace(hour=5), morning.replace(hour=12)
        firsts = []
        for ev in dedupe_events(await self.google.events(lo, hi)):
            if ev.get("all_day"):
                continue
            try:
                begins = datetime.fromisoformat(str(ev["start"]))
            except (KeyError, ValueError):
                continue
            begins = begins if begins.tzinfo else begins.replace(tzinfo=now.tzinfo)
            if lo <= begins < hi:
                firsts.append((begins, str(ev.get("title") or "your first thing"), ev))
        return min(firsts, key=lambda f: f[0]) if firsts else None

    def _shipments(self, now: datetime) -> list[dict[str, Any]]:
        """A carrier saying delayed, attempted or held: what happened and the next delivery window."""
        out: list[dict[str, Any]] = []
        if self.packages is not None and hasattr(self.packages, "exceptions"):
            out += self.packages.exceptions(now.date())
        if self.usps is not None:  # USPS Informed Delivery: what's in the mailbox today
            out += self.usps.heads_up()
        if self.taxdocs is not None:  # tax forms a week past their send-by date with no notice
            out += self.taxdocs.heads_up()
        return out

    def _checkin(self, now: datetime) -> list[dict[str, Any]]:
        """One gentle line with the smallest next step when the plan has sat 3+ days in a crunch."""
        if self.inactivity is None:
            return []
        line = self.inactivity.check()
        return [line] if line else []

    def _trials(self, now: datetime) -> list[dict[str, Any]]:
        """A coaching lead's day 3 check-in or day 10 conversation, on its day."""
        return self.trials.heads_up() if self.trials is not None else []

    def _anniversary(self, now: datetime) -> list[dict[str, Any]]:
        """A quiet line on the day itself (the spoken one goes out once from ``tick``)."""
        return self.anniversaries.heads_up() if self.anniversaries is not None else []

    async def _coursework(self, now: datetime) -> list[dict[str, Any]]:
        if self.courses is None or not getattr(self.courses, "enabled", False):
            return []
        if self.coursework is not None and getattr(self.coursework, "quiet", False):
            return []  # The user asked for a break from school talk
        from ..integrations.coursecal import heads_up_items

        out = heads_up_items(await self.courses.upcoming(3), now)
        if self.coursework is not None:
            out += await self.coursework.heads_up(now)  # "start today" on the day an assignment should begin
        return out

    async def _fit(self, now: datetime) -> list[dict[str, Any]]:
        """One line when what's due won't fit in the free hours before it (silent when it fits)."""
        willfit = getattr(self, "willfit", None)
        return await willfit.heads_up(now) if willfit is not None else []

    def _plan(self, now: datetime) -> list[dict[str, Any]]:
        if self.fresh is None or not getattr(self.fresh, "available", False):
            return []
        out = []
        moved = self.fresh.snapshot().get("moved_in") if hasattr(self.fresh, "snapshot") else ""
        if moved:
            days = (datetime.fromisoformat(moved).date() - now.date()).days
            if 0 <= days <= 14:  # the countdown to keys in hand
                day_name = datetime.fromisoformat(moved).strftime("%a")
                text = ("Move-in day" if days == 0 else "Move-in tomorrow" if days == 1
                        else f"Move-in in {days} days ({day_name})")
                out.append({"key": f"plan:movein:{now:%Y-%m-%d}", "kind": "plan", "icon": "home", "text": text,
                            "tone": "warn" if days <= 2 else "", "rank": 2 if days <= 2 else 6, "urgent": False})
        for item in self.fresh.open_items()[:6]:
            left = item.get("days_left")
            if left is None or not -1 <= left <= 1:  # a date more than a day gone isn't raised again
                continue
            text = (f"Past its date: {item['title']}" if left < 0 else
                    f"Due {'today' if left == 0 else 'tomorrow'}: {item['title']}")
            out.append({"key": f"plan:{item['key']}:{now:%Y-%m-%d}", "kind": "plan", "icon": "walk",
                        "tone": "warn" if left <= 0 else "", "text": text, "rank": 2, "urgent": False})
        return out[:3]

    # ---------------------------------------------------------------- snooze
    def snoozed(self) -> dict[str, dict[str, Any]]:
        """Live snoozes by family: {'plan:jf': {'until': ts, 'text': ...}}. Expired ones drop out."""
        try:
            data = json.loads(self.db.get_setting(_SNOOZED, "{}") or "{}")
        except json.JSONDecodeError:
            data = {}
        now = self.clock.now().timestamp()
        home = getattr(self.presence, "state", "") == "home" and not self.simulated
        data = data if isinstance(data, dict) else {}
        if home and any(isinstance(v, dict) and v.get("home") for v in data.values()):
            # "until I'm home" is over once he is: leaving again must not hide it again
            data = {k: v for k, v in data.items() if not (isinstance(v, dict) and v.get("home"))}
            self.db.set_setting(_SNOOZED, json.dumps(data))
        return {k: v for k, v in data.items() if isinstance(v, dict) and float(v.get("until") or 0) > now}

    def snooze(self, key: str, span: str, text: str = "", at: str = "") -> dict[str, Any]:
        if not str(key or "").strip():
            raise ValueError("say which heads-up to snooze")
        now = self.clock.now()
        if span == "at":
            try:
                until = datetime.fromisoformat(str(at))
            except ValueError:
                raise ValueError("'at' needs a time like 2026-12-05T18:30") from None
            until = until if until.tzinfo else until.replace(tzinfo=now.tzinfo)
            if not now < until <= now + AT_CAP:
                raise ValueError("snooze to a time in the next 8 days")
        else:
            until = snooze_until(span, now)
        live = self.snoozed()
        family = snooze_family(key)
        live[family] = {"until": until.timestamp(), "text": str(text or "")[:160], "span": span,
                        **({"home": True} if span == "home" else {})}
        self.db.set_setting(_SNOOZED, json.dumps(live))
        back = "when you're home" if span == "home" else _when(until, now)
        return {"key": family, "until": until.isoformat(timespec="minutes"), "back": back}

    async def landing(self) -> datetime | None:
        """When the trip in the air now (or leaving within a day) lands: the last leg's arrival, connections
        included. None without a real calendar or a flight."""
        if self.google is None or getattr(self.google, "name", "") == "fixture":
            return None
        from ..integrations.google import dedupe_events

        now = self.clock.now()
        legs = []
        for e in dedupe_events(await self.google.events(now - timedelta(hours=12), now + timedelta(hours=36))):
            if not FLIGHT.search(str(e.get("title") or "")) or not e.get("end"):
                continue
            try:
                start = datetime.fromisoformat(str(e["start"])).astimezone(now.tzinfo)
                end = datetime.fromisoformat(str(e["end"])).astimezone(now.tzinfo)
            except (KeyError, ValueError):
                continue
            legs.append((start, end))
        legs.sort()
        landing = None
        for start, end in legs:
            if landing is None:
                if end > now and start <= now + timedelta(hours=24):
                    landing = end
            elif start - landing <= timedelta(hours=6):  # a connection: same trip
                landing = max(landing, end)
        return landing

    async def snooze_options(self) -> list[dict[str, Any]]:
        """The snooze choices that fit right now: always 1 h / tonight / tomorrow, plus 'after you land' on a
        travel day, 'when I'm home' while the phone is away, and 'Monday 9 AM' from Friday to Sunday."""
        now = self.clock.now()
        out: list[dict[str, Any]] = [{"until": "1h", "label": "1 h"}]
        tonight = snooze_until("tonight", now)
        if tonight.date() == now.date():
            out.append({"until": "tonight", "label": f"tonight {_when(tonight, now)[3:]}"})
        out.append({"until": "tomorrow", "label": "tomorrow 7 AM"})
        try:
            land = await self.landing()
        except Exception:  # noqa: BLE001
            log.debug("snooze landing lookup failed", exc_info=True)
            land = None
        if land is not None:
            at = land + LAND_PAD
            out.insert(1, {"until": "at", "at": at.isoformat(timespec="minutes"), "label": "after you land"})
        if getattr(self.presence, "state", "") == "away" and not self.simulated:
            out.insert(1, {"until": "home", "label": "when I'm home"})
        if now.weekday() >= 4:
            out.append({"until": "monday", "label": "Monday 9 AM"})
        return out

    def unsnooze(self, key: str) -> bool:
        live = self.snoozed()
        if live.pop(snooze_family(key), None) is None:
            return False
        self.db.set_setting(_SNOOZED, json.dumps(live))
        return True

    # ---------------------------------------------------------------- mute ("stop telling me about X")
    def muted(self) -> list[dict[str, Any]]:
        """The user's standing mutes. One whose rule he removed on the Memory page is gone too, so the two never
        disagree."""
        from . import mutes

        live = mutes.load(self.db)
        store = getattr(self.learning, "store", None)
        now = self.clock.now()
        lapsed = [m for m in live if mutes.expired(m, now)]  # a time-boxed mute ends on its own, rule and all
        kept = [m for m in live if m not in lapsed and (store is None or not m.get("rule_id")
                                                         or (store.get(int(m["rule_id"])) or {}).get("status") == "active")]
        if len(kept) != len(live):
            mutes.save(self.db, kept)
        for m in lapsed:
            if m.get("rule_id") and store is not None:
                try:
                    store.forget(int(m["rule_id"]))
                except Exception:  # noqa: BLE001
                    log.debug("lapsed mute rule not removed", exc_info=True)
        return kept

    def mute(self, which: str, item: dict[str, Any] | None = None, until: datetime | None = None,
             anywhere: bool = False) -> dict[str, Any]:
        """Mute a whole topic named in the user's words ('the weather', 'birthdays'), or else the one recurring
        heads-up ``item`` he pointed at. Saved as a rule in his words. ``until`` lifts it on its own then;
        ``anywhere`` (a topic only) keeps it out of everything Basil says unasked, not just the heads-ups.
        Raises ValueError when it's unclear."""
        from . import mutes

        topic = mutes.topic_for(which)
        if topic:  # a strict one is its own entry ("hush:"), so it never replaces a standing mute of the topic
            entry: dict[str, Any] = {"id": f"{'hush' if anywhere else 'kind'}:{topic}", "type": "kind",
                                     "kinds": list(mutes.TOPICS[topic][0]), "label": topic}
            if anywhere:
                entry["strict"] = True
        elif item and item.get("key"):
            family = snooze_family(item["key"])
            entry = {"id": f"key:{family}", "type": "key", "family": family,
                     "label": str(item.get("text") or family)[:120]}
        else:
            raise ValueError("say what to stop mentioning: a topic like the weather, birthdays or packages, "
                             "or words from the heads-up")
        if until is not None:
            if until.tzinfo is None:
                until = until.replace(tzinfo=self.clock.now().tzinfo)
            if until <= self.clock.now():
                raise ValueError("'until' has to be in the future")
            entry["until"] = until.isoformat(timespec="minutes")
        live = self.muted()
        old = next((m for m in live if m["id"] == entry["id"]), None)
        if old is not None:
            old_until = mutes._until(old)
            if old_until is None or (until is not None and until <= old_until):
                return {**old, "already": True}  # a standing one stays; a longer one already covers it
            self.unmute(old["id"])  # a shorter time-boxed one gives way: a fresh rule in his new words
            live = self.muted()
        entry["at"] = self.clock.now().isoformat(timespec="minutes")
        if self.learning is not None:
            try:
                entry["rule_id"] = self.learning.add_rule(
                    mutes.rule_words(entry["label"], entry["type"] == "kind", until, bool(entry.get("strict"))))
            except Exception:  # noqa: BLE001
                log.debug("mute rule not saved", exc_info=True)
        live.append(entry)
        mutes.save(self.db, live)
        return entry

    def unmute(self, mute_id: str) -> bool:
        """Undo a mute (and the rule that went with it)."""
        from . import mutes

        live = mutes.load(self.db)
        gone = [m for m in live if m.get("id") == mute_id]
        if not gone:
            return False
        mutes.save(self.db, [m for m in live if m.get("id") != mute_id])
        store = getattr(self.learning, "store", None)
        for m in gone:
            if m.get("rule_id") and store is not None:
                try:
                    store.forget(int(m["rule_id"]))
                except Exception:  # noqa: BLE001
                    log.debug("mute rule not removed", exc_info=True)
        return True

    def _is_muted(self, kind: str, mutes_now: list[dict[str, Any]] | None = None) -> bool:
        from . import mutes

        return kind in mutes.muted_kinds(self.muted() if mutes_now is None else mutes_now)

    async def items(self, include_snoozed: bool = False) -> list[dict[str, Any]]:
        """Everything worth a glance right now, most pressing first, minus what the user snoozed or muted. Each
        source fails on its own."""
        from . import mutes

        found = await self._all_items()
        held_for_good = self.muted()
        if held_for_good:
            kinds, families = mutes.muted_kinds(held_for_good), mutes.muted_families(held_for_good)
            found = [i for i in found if i.get("kind") not in kinds
                     and snooze_family(i.get("key", "")) not in families]
        if include_snoozed:
            return found
        held = self.snoozed()
        return [i for i in found if snooze_family(i.get("key", "")) not in held] if held else found

    async def _contradictions(self, now: datetime) -> list[dict[str, Any]]:
        catcher = getattr(self, "contradictions", None)  # set by the app once the missions exist
        return await catcher.heads_up(now) if catcher is not None else []

    async def _census(self, now: datetime) -> list[dict[str, Any]]:
        first = getattr(self, "census", None)  # set by the app: said once, the day Home Assistant first answers
        return await first.heads_up(now) if first is not None else []

    async def _sensors(self, now: datetime) -> list[dict[str, Any]]:
        watch = getattr(self, "sensors", None)  # set by the app: a motion or door sensor that went quiet
        return await watch.heads_up(now) if watch is not None else []

    async def _camerawatch(self, now: datetime) -> list[dict[str, Any]]:
        watch = getattr(self, "camerawatch", None)  # set by the app: a Frigate camera that stopped sending video
        return await watch.heads_up(now) if watch is not None else []

    async def _terms(self, now: datetime) -> list[dict[str, Any]]:
        """A term starting within two weeks with no certification email seen (quiet with the school talk)."""
        terms = getattr(self, "terms", None)
        if terms is None or getattr(self.coursework, "quiet", False):
            return []
        return await terms.heads_up(now)

    async def _taxwatch(self, now: datetime) -> list[dict[str, Any]]:
        """A new assessment, tax or renewal notice, with the change from the year before."""
        watch = getattr(self, "taxwatch", None)
        return await watch.heads_up(now) if watch is not None else []

    async def _papers(self, now: datetime) -> list[dict[str, Any]]:
        """A filed paper that says it expires soon. Reading PDFs runs off the event loop."""
        papers = getattr(self, "papers", None)
        return await asyncio.to_thread(papers, now.date()) if papers is not None else []

    async def _all_items(self) -> list[dict[str, Any]]:
        now = self.clock.now()
        found: list[dict[str, Any]] = []
        # The sources that may wait on the network run side by side, each under its own limit. One at a time, with the
        # internet down, a hung weather or calendar call used up the caller's whole budget, and
        # every source after it (training, coursework, freeze, snow, fit) was dropped unawaited. Now a stuck source
        # sits that one refresh out by itself, and a cancel stops them all cleanly.
        sources = (("weather", self._weather), ("calendar", self._calendar), ("route weather", self._route_weather),
                   ("conflicts", self._conflicts), ("plans weather", self._plans_weather),
                   ("training", self._training), ("coursework", self._coursework), ("freeze", self._freeze),
                   ("snow", self._snow), ("fit", self._fit), ("contradictions", self._contradictions),
                   ("census", self._census), ("sensors", self._sensors), ("cameras", self._camerawatch), ("terms", self._terms),
                   ("tax and insurance", self._taxwatch), ("papers", self._papers))

        async def one(source: Any) -> list[dict[str, Any]]:
            return await asyncio.wait_for(source(now), SOURCE_S)

        results = await asyncio.gather(*(one(source) for _, source in sources), return_exceptions=True)
        for (name, _), result in zip(sources, results):
            if isinstance(result, BaseException):
                log.debug("heads-up %s failed", name, exc_info=result)
            else:
                found += result
        for name, fn in (("recovery", self._recovery), ("plan", self._plan), ("deadlines", self._deadlines),
                         ("maintenance", self._maintenance), ("people", self._people),
                         ("check-in", self._checkin), ("shipments", self._shipments),
                         ("anniversary", self._anniversary), ("trials", self._trials)):
            try:
                found += fn(now)
            except Exception:  # noqa: BLE001
                log.debug("heads-up %s failed", name, exc_info=True)
        for fn in self.extras:
            try:
                found += fn(now)
            except Exception:  # noqa: BLE001
                log.debug("heads-up extra failed", exc_info=True)
        if any(i.get("kind") == "training" for i in found):  # the swap already carries the low-readiness numbers
            found = [i for i in found if not str(i.get("key", "")).startswith("health:low:")]
        found.sort(key=lambda i: i.get("rank", 9))
        return [{k: v for k, v in i.items() if k != "rank"} for i in found]

    # ---------------------------------------------------------------- the evening look-ahead
    async def evening(self) -> str:
        """One spoken rundown of tomorrow: first events, a flight and when to be at the airport, the
        forecast if it's worth dressing or driving for, and what's due. Empty when there's nothing."""
        now = self.clock.now()
        tomorrow = (now + timedelta(days=1)).date()
        parts: list[str] = []
        from . import mutes

        quiet = mutes.muted_kinds(self.muted())  # topics the user said to stop mentioning stay out of the rundown
        if self.google is not None:
            from ..integrations.google import dedupe_events

            start = datetime.combine(tomorrow, datetime.min.time(), tzinfo=now.tzinfo)
            try:
                events = [e for e in dedupe_events(await self.google.events(start, start + timedelta(days=1)))
                          if not e.get("all_day") and str(e.get("start", ""))[:10] >= tomorrow.isoformat()]
            except Exception:  # noqa: BLE001
                events = []
            said: list[str] = []
            flown = False
            for ev in events[:4]:
                begins = datetime.fromisoformat(str(ev["start"]))
                clock = begins.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
                title = str(ev.get("title") or "something")
                if FLIGHT.search(title):
                    code = CODE.search(title)
                    name = f"{code.group(1)} {code.group(2)}" if code else "your flight"
                    if flown:  # a connection: you're already at an airport
                        said.append(f"the connection, {name}, at {clock}")
                    else:
                        by = (begins - AIRPORT_LEAD).strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
                        said.append(f"{name} at {clock}, so be at the airport by {by}")
                    flown = True
                    continue
                said.append(f"{title} at {clock}")
            if said:
                parts.append("Tomorrow: " + (", then ".join(said) if len(said) <= 2
                                            else ", ".join(said[:-1]) + ", and " + said[-1]) + ".")
            # No packing or charging lines: The user knows how to travel. Only what he can't see himself.
            try:
                clashes = await self.conflicts(tomorrow)
            except Exception:  # noqa: BLE001
                clashes = []
            if clashes and "conflict" not in quiet:
                parts.append(("One clash: " if len(clashes) == 1 else f"{len(clashes)} clashes: ")
                             + " ".join(c["text"] for c in clashes[:2]))
            # an early start counted back from his own step lengths and taught drives
            early = None
            if self.morningplan is not None:
                try:
                    forecast = await self.leaveby.forecast() if self.leaveby is not None else {}
                    early = self.morningplan.for_events(events, tomorrow, forecast)
                except Exception:  # noqa: BLE001
                    log.debug("morning plan failed", exc_info=True)
            if early:
                parts.append(early["text"])
            # low battery before a heavy, early day: the bedtime that gets him his own usual night
            if "health" not in quiet and getattr(self.google, "name", "") != "fixture":
                from .bedtime import bedtime_target

                try:
                    bed = bedtime_target(self.db, events, now,
                                         wake=datetime.fromisoformat(early["wake_iso"]) if early else None)
                except Exception:  # noqa: BLE001
                    log.debug("bedtime target failed", exc_info=True)
                    bed = None
                if bed:
                    parts.append(bed["text"])
        if self.packages is not None and "package" not in quiet:
            try:
                landing = [p["label"] for p in self.packages.arriving(now.date())
                           if p.get("expected") == tomorrow.isoformat() and p.get("status") != "delivered"]
            except Exception:  # noqa: BLE001
                landing = []
            if landing:
                names = landing[:3] + ([f"{len(landing) - 3} more"] if len(landing) > 3 else [])
                parts.append("Arriving tomorrow: " + (", ".join(names[:-1]) + " and " + names[-1]
                                                      if len(names) > 1 else names[0]) + ".")
        landing_line = ""
        if "weather" not in quiet:
            try:
                landing_line = await self._landing_forecast(now, tomorrow)
            except Exception:  # noqa: BLE001
                log.debug("landing forecast failed", exc_info=True)
        if landing_line:  # a travel day: where he'll be when he lands beats home's daily high
            parts.append(landing_line)
        if self.weather is not None and getattr(self.weather, "enabled", False) and "weather" not in quiet:
            day = None
            if not landing_line:
                try:
                    w = await self.weather.get()
                    day = next((d for d in w.get("days") or [] if d.get("date") == tomorrow.isoformat()), None)
                except Exception:  # noqa: BLE001
                    day = None
            if day:
                slick = any(word in str(day.get("label", "")).lower() for word in SLICK)
                pct = day.get("precip_pct")
                place = f"{self.home_place}: " if self.home_place else ""
                parts.append(f"{place}{round(day['high_f'])} and {str(day['label']).lower()}"
                             + (f", {pct}% chance" if slick and pct else "") + ".")
            try:
                snow = await self._snow(now)
            except Exception:  # noqa: BLE001
                snow = []
            if snow:
                line = snow[0]["text"].replace('"', " inches")
                parts.append(line[0].upper() + line[1:] + ".")
        if self.fresh is not None and getattr(self.fresh, "available", False) and "plan" not in quiet:
            due = [i for i in self.fresh.open_items()[:6] if i.get("days_left") == 1]
            if due:
                parts.append(f"Due tomorrow: {due[0]['title']}.")
        return " ".join(parts)

    async def trip_landing(self, now: datetime | None = None) -> str:
        """The final landing of the trip under way or coming up, with that airport's forecast at the hour he
        lands, for the travel card: 'Landing in Springfield around 12:16 AM: 21 and light snow.' A leg that lands
        after midnight belongs to tomorrow's calendar, so tomorrow is checked before today."""
        now = now or self.clock.now()
        for day in (now.date() + timedelta(days=1), now.date()):
            line = await self._landing_forecast(now, day)
            if line:
                return line
        return ""

    async def landing_brief(self, leg: dict[str, Any]) -> str:
        """The last leg of a trip has landed: where, the weather on the ground now, and the next thing on the
        calendar. 'Landed in Springfield at 12:16 AM. 26 and overcast on the ground. Next: Cable install at 8 AM.'"""
        from ..integrations import airports

        now = self.clock.now()
        _origin, dest = airports.legs(str(leg.get("title") or ""), str(leg.get("location") or ""))
        when = _clock(leg["arr"].astimezone(now.tzinfo))
        parts: list[str] = []
        if dest and dest in airports.AIRPORTS:
            prep = "at" if dest in ("ORD", "MDW", "JFK", "LGA") else "in"
            parts.append(f"Landed {prep} {airports.AIRPORTS[dest][0]} at {when}.")
            try:
                wx = await self._airport_weather(dest)
            except Exception:  # noqa: BLE001
                wx = {}
            key = now.strftime("%Y-%m-%dT%H:00")
            hour = next((h for h in (wx.get("hours") or []) if str(h.get("time", ""))[:16] == key), None)
            if wx.get("available", True) and hour and hour.get("temp_f") is not None:
                parts.append(f"{round(hour['temp_f'])} and {str(hour.get('label') or '').lower()} on the ground.")
        else:
            parts.append(f"Landed at {when}.")
        nxt = await self._next_event_line(now)
        if nxt:
            parts.append(nxt)
        return " ".join(parts)

    async def _next_event_line(self, now: datetime) -> str:
        """'Next: Cable install at 8 AM.' The first timed, non-flight event in the next 24 hours."""
        if self.google is None:
            return ""
        try:
            events = await self.google.events(now, now + timedelta(hours=24))
        except Exception:  # noqa: BLE001
            return ""
        upcoming: list[tuple[datetime, str]] = []
        for ev in events:
            title = str(ev.get("title") or "").strip()
            if not title or ev.get("all_day") or FLIGHT.search(title):
                continue
            try:
                start = datetime.fromisoformat(str(ev["start"]))
            except (KeyError, ValueError):
                continue
            start = start.replace(tzinfo=now.tzinfo) if start.tzinfo is None else start.astimezone(now.tzinfo)
            if start > now:
                upcoming.append((start, title))
        if not upcoming:
            return ""
        start, title = min(upcoming)
        from ..redact import strip_street_address

        title = strip_street_address(title)  # the brief is stored as a notification: no house number and street
        days = (start.date() - now.date()).days
        day = "" if days == 0 else " tomorrow" if days == 1 else f" {start:%A}"
        short = title if len(title) <= 60 else title[:58].rsplit(" ", 1)[0].rstrip(" ,.;-") + "…"  # on a word
        return f"Next: {short}{day} at {_clock(start)}."

    async def _landing_forecast(self, now: datetime, day: Any) -> str:
        """On a travel day, the forecast at the airport of the last landing that day, at the hour he lands:
        'Landing in Denver around 7:10 PM: 24 and light snow, 60% chance.' Empty when there's no flight
        with a known destination and landing time, or the forecast doesn't reach that hour."""
        if self.google is None:
            return ""
        from ..integrations import airports
        from ..integrations.google import dedupe_events

        start = datetime.combine(day, datetime.min.time(), tzinfo=now.tzinfo)
        try:
            events = dedupe_events(await self.google.events(start, start + timedelta(days=1)))
        except Exception as exc:  # noqa: BLE001
            log.debug("landing forecast: calendar read failed: %s", exc)
            return ""
        landing:tuple[datetime, str] | None = None
        for ev in events:
            title = str(ev.get("title") or "")
            if ev.get("all_day") or not FLIGHT.search(title):
                continue
            try:
                dep = datetime.fromisoformat(str(ev["start"]))
                arr = datetime.fromisoformat(str(ev.get("end") or ev["start"]))
            except (KeyError, ValueError):
                continue
            if arr.tzinfo is None:
                arr = arr.replace(tzinfo=now.tzinfo)
            if dep.tzinfo is None:
                dep = dep.replace(tzinfo=now.tzinfo)
            _origin, dest = airports.legs(title, str(ev.get("location") or ""))
            if not dest or arr <= dep or arr.astimezone(now.tzinfo).date() != day:
                continue
            if landing is None or arr > landing[0]:
                landing = (arr, dest)
        if landing is None:
            return ""
        arr, code = landing
        forecast = await self._airport_weather(code)
        if not forecast.get("available", True):
            return ""
        local = arr.astimezone(now.tzinfo)
        key = local.strftime("%Y-%m-%dT%H:00")
        hour = next((h for h in forecast.get("hours") or [] if str(h.get("time", ""))[:16] == key), None)
        if not hour or hour.get("temp_f") is None:
            return ""
        label = str(hour.get("label") or "").lower()
        pct = hour.get("precip_pct")
        slick = any(w in label for w in (*SLICK, "rain", "storm", "fog"))
        clock = local.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
        name = airports.AIRPORTS[code][0]
        prep = "at" if code in ("ORD", "MDW", "JFK", "LGA") else "in"  # airports named for themselves, not a city
        return (f"Landing {prep} {name} around {clock}: {round(hour['temp_f'])} and {label}"
                + (f", {pct}% chance" if slick and pct else "") + ".")

    async def evening_tick(self) -> str:
        """Say the look-ahead once a day at ``evening_time`` (it goes through the notifier, so quiet hours hold)."""
        if self.notifier is None or not self.evening_time:
            return ""
        now = self.clock.now()
        hour, minute = (int(x) for x in self.evening_time.split(":"))
        if (now.hour, now.minute) < (hour, minute) or now.hour >= 22:
            return ""
        if self.db.get_setting("headsup.evening_date") == now.date().isoformat():
            return ""
        if self._is_muted("evening"):
            return ""
        self.db.set_setting("headsup.evening_date", now.date().isoformat())
        text = await self.evening()
        if text:
            await self.notifier.notify("evening", text)
        return text

    # ---------------------------------------------------------------- welcome home
    async def arrival_tick(self) -> str:
        """When the last leg of a trip lands, leave one warm note. Landing late means quiet hours hold it
        for the morning, which is when it's nicest to read anyway."""
        if self.google is None or self.notifier is None:
            return ""
        from ..integrations.google import dedupe_events

        now = self.clock.now()
        try:
            events = dedupe_events(await self.google.events(now - timedelta(hours=12), now + timedelta(hours=12)))
        except Exception as exc:  # noqa: BLE001  signed out or offline: no flights to see, try again next round
            log.debug("welcome home: calendar read failed: %s", exc)
            return ""
        flights =sorted((e for e in events if not e.get("all_day") and FLIGHT.search(str(e.get("title") or ""))),
                         key=lambda e: str(e.get("end", "")))
        landed = [f for f in flights if datetime.fromisoformat(str(f["end"])) <= now]
        ahead = [f for f in flights if datetime.fromisoformat(str(f["start"])) > now]
        if not landed or ahead:
            return ""  # nothing landed yet, or another leg is still to fly
        last = landed[-1]
        if now - datetime.fromisoformat(str(last["end"])) > timedelta(hours=6):
            return ""
        key = f"headsup.arrived.{last.get('id') or last.get('title')}"
        if self.db.get_setting(key):
            return ""
        self.db.set_setting(key, now.isoformat())
        where = ""
        title = str(last.get("title") or "")
        if " to " in title:
            where = title.rsplit(" to ", 1)[1].split("(")[0].strip()
        text = f"Welcome back{f' to {where}' if where else ''}. You made it."
        nxt = None
        if self.fresh is not None and getattr(self.fresh, "available", False):
            items = self.fresh.open_items()
            nxt = items[0]["title"] if items else None
        moved = self.fresh.snapshot().get("moved_in") if self.fresh is not None and hasattr(self.fresh, "snapshot") else ""
        if moved:
            days = (datetime.fromisoformat(moved).date() - now.date()).days
            if 0 < days <= 14:
                text += f" {days} day{'s' if days != 1 else ''} until move-in."
        if nxt:
            text += f" When you're rested, the next step is {nxt}."
        await self.notifier.notify("heads_up", text)
        return text

    # ---------------------------------------------------------------- speaking up
    def _announced(self) -> dict[str, float]:
        try:
            data = json.loads(self.db.get_setting(_ANNOUNCED, "{}") or "{}")
        except json.JSONDecodeError:
            data = {}
        # the stamp is the last time the item was still urgent (tick refreshes it), so a line stays said for as
        # long as its facts stand and is forgotten three days after the item resolves
        cutoff = self.clock.now().timestamp() - 3 * 86400
        return {k: v for k, v in data.items() if v >= cutoff}

    async def tick(self) -> list[str]:
        """Say each urgent heads-up once. Returns what was announced."""
        if self.notifier is None:
            return []
        seen = self._announced()
        said = []
        stamp = self.clock.now().timestamp()
        refreshed = False
        for item in await self.items():
            if not item.get("urgent"):
                continue
            if item["key"] in seen:
                if stamp - seen[item["key"]] > 60:  # still urgent: keep it said, at most one write a minute
                    seen[item["key"]] = stamp
                    refreshed = True
                continue
            if len(said) >= MAX_PER_TICK:
                break  # the rest stay unmarked and go out on a later pass
            seen[item["key"]] = self.clock.now().timestamp()
            # saved before speaking: a restart or a failure mid-way never makes the ones already said repeat
            self.db.set_setting(_ANNOUNCED, json.dumps(seen))
            await self.notifier.notify("heads_up", item.get("say") or f"Heads up: {item['text']}.")
            said.append(item["key"])
            self.db.set_setting(_LAST_SAID, json.dumps({k: item.get(k) for k in ("key", "kind", "text")}))
        if refreshed:
            self.db.set_setting(_ANNOUNCED, json.dumps(seen))
        if self.anniversaries is not None:
            try:  # once, ever, on the day: "One month since we started..."
                if await self.anniversaries.tick():
                    said.append("anniversary")
            except Exception:  # noqa: BLE001
                log.debug("anniversary tick failed", exc_info=True)
        return said

    def start(self, every_s: float = 300.0) -> None:
        async def loop() -> None:
            await asyncio.sleep(30)
            while True:
                try:
                    await self.tick()
                    await self.evening_tick()
                    await self.arrival_tick()
                except Exception:  # noqa: BLE001
                    log.exception("heads-up check failed")
                await asyncio.sleep(every_s)

        self._task = asyncio.get_running_loop().create_task(loop(), name="heads-up")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)


def register_headsup_tools(registry: Any, headsup: HeadsUp) -> None:
    from ..skills.registry import Tool, obj_schema
    from .headsup_why import why

    async def heads_up(a: dict[str, Any], c: Any) -> Any:
        items = await headsup.items()
        return {"items": [{k: i[k] for k in ("kind", "text", "urgent")} for i in items],
                "note": "What's coming that the user should know about: weather, calendar, recovery, plan deadlines."}

    registry.register(Tool("heads_up", "What's coming up that's worth knowing: slick weather, an event about to "
                                       "start, a flight, low recovery, plan steps due. Use for \"anything I should "
                                       "know?\" or \"what's coming up?\".", obj_schema(), heads_up,
                           category="info", timeout_s=30))

    async def why_heads_up(a: dict[str, Any], c: Any) -> Any:
        which = str(a.get("which") or "")
        words = _words(which)
        if words:
            items = await headsup.items(include_snoozed=True)
            scored = [(_hits(which, i), n, i) for n, i in enumerate(items)]
            hits = [s for s in scored if s[0]]
            item = max(hits, key=lambda s: (s[0], -s[1]))[2] if hits else None
        else:
            try:
                item = json.loads(headsup.db.get_setting(_LAST_SAID, "") or "null")
            except json.JSONDecodeError:
                item = None
        if not item:
            return {"error": "no matching heads-up" if words else "I haven't spoken a heads-up yet"}
        return {"heads_up": item["text"], "why": why(item), "note": "Give the reason as written, in a line or two."}

    registry.register(Tool(
        "why_heads_up", "The data and rule behind a heads-up (\"why did you tell me that?\"). Leave which empty for "
                        "the last one spoken, or give words from the one he means.",
        obj_schema({"which": {"type": "string"}}, []), why_heads_up, category="info", timeout_s=30))

    async def snooze_heads_up(a: dict[str, Any], c: Any) -> Any:
        span = str(a.get("until") or "1h")
        which = str(a.get("which") or "").lower()
        items = await headsup.items(include_snoozed=True)
        best, score = None, 0
        for item in items:
            hits = _hits(which, item)
            if hits > score:
                best, score = item, hits
        if best is None and len(items) == 1:
            best = items[0]
        if best is None:
            return {"error": "no heads-up matches that", "showing": [i["text"] for i in items][:6]}
        at = ""
        if span == "after_landing":
            land = await headsup.landing()
            if land is None:
                return {"error": "no flight on the calendar in the next day"}
            span, at = "at", (land + LAND_PAD).isoformat(timespec="minutes")
        try:
            out = headsup.snooze(best["key"], span, best.get("text", ""), at)
        except ValueError as exc:
            return {"error": str(exc)}
        return {"snoozed": best["text"], "back": out["back"],
                "note": "Confirm in a few words: what's snoozed and when it comes back."}

    registry.register(Tool("snooze_heads_up", "Snooze one heads-up so it stops showing and won't be said until "
                                              "later: for an hour, until tonight, tomorrow morning, Monday 9 AM, "
                                              "after the user's flight lands, or until his phone is home. Use for "
                                              "\"snooze that\", \"not now\", \"remind me when I land\".",
                           obj_schema({"which": {"type": "string", "description": "words from the heads-up"},
                                       "until": {"type": "string", "enum": [s for s in SNOOZE_SPANS if s != "at"]
                                                 + ["after_landing"]}}, ["which"]),
                           snooze_heads_up, category="info", timeout_s=30))

    async def mute_heads_up(a: dict[str, Any], c: Any) -> Any:
        which = str(a.get("which") or "").strip()
        if getattr(c, "source", "chat") in ("autonomous", "scheduler", "skill"):
            return {"error": "only the user can mute what Basil mentions"}
        item = None
        from . import mutes

        if not mutes.topic_for(which):  # not a whole topic: the one heads-up his words point at
            best, score = None, 0
            for i in await headsup.items(include_snoozed=True):
                hits = _hits(which, i)
                if hits > score:
                    best, score = i, hits
            item = best
        until = None
        if a.get("until"):
            try:
                until = datetime.fromisoformat(str(a["until"]).strip())
            except ValueError:
                return {"error": "until is a local date and time like 2026-11-29T08:00"}
            if until.tzinfo is None:
                until = until.replace(tzinfo=headsup.clock.now().tzinfo)
            if until - headsup.clock.now() > timedelta(days=120):
                return {"error": "a time-boxed mute lasts at most 120 days; for good, leave out until"}
        try:
            out = headsup.mute(which, item, until=until, anywhere=bool(a.get("anywhere")))
        except ValueError as exc:
            return {"error": str(exc), "topics": list(mutes.TOPICS)}
        lifts = f" It lifts on its own at {out['until']}." if out.get("until") else ""
        return {"muted": out["label"], "already": bool(out.get("already")), "id": out["id"],
                "until": out.get("until"), "anywhere": bool(out.get("strict")),
                "note": "Confirm in a few words what you'll stop mentioning (and until when), and that Us → 'Things "
                        "I've stopped mentioning' has an undo." + lifts}

    async def unmute_heads_up(a: dict[str, Any], c: Any) -> Any:
        which = str(a.get("which") or "").strip().lower()
        from . import mutes

        live = headsup.muted()
        topic = mutes.topic_for(which)
        target = next((m for m in live if topic and m["id"] == f"hush:{topic}"), None) or next(
            (m for m in live if topic and m["id"] == f"kind:{topic}"), None) or next(
            (m for m in live if which and (which in m["label"].lower() or m["label"].lower() in which)), None)
        if target is None:
            return {"error": "nothing muted matches that", "muted": [m["label"] for m in live]}
        headsup.unmute(target["id"])
        return {"unmuted": target["label"]}

    registry.register(Tool("mute_heads_up", "Stop mentioning a topic (weather, flights, birthdays, packages "
                                            "and mail, deadlines, coursework (homework, classes), house jobs,"
                                            " calendar clashes, recovery and training, plan steps, the "
                                            "evening look-ahead) or one recurring heads-up, for \"stop telling"
                                            " me about X\" or \"no homework talk until Sunday\". Saved as a rule"
                                            " in their words. until: when it lifts, local ISO time ('until "
                                            "Sunday' = that Sunday 08:00). anywhere: true when they say not to"
                                            " mention it at all (also kept out of the briefing, notices, "
                                            "plans, scorecard and staff reports). For 'not now' on one heads-"
                                            "up use snooze_heads_up.",
                           obj_schema({"which": {"type": "string", "description": "The user's words for what to stop"},
                                       "until": {"type": "string", "description": "e.g. 2026-11-29T08:00"},
                                       "anywhere": {"type": "boolean"}},
                                      ["which"]), mute_heads_up, category="info", timeout_s=30))
    registry.register(Tool("unmute_heads_up", "Undo a mute so Basil mentions that topic again. Use for \"you can "
                                              "tell me about the weather again\".",
                           obj_schema({"which": {"type": "string", "description": "the topic or words of the mute"}},
                                      ["which"]), unmute_heads_up, category="info", timeout_s=10))

    async def conflict_radar(a: dict[str, Any], c: Any) -> Any:
        days = max(1, min(14, int(a.get("days") or 7)))
        today = headsup.clock.now().date()
        found = []
        for offset in range(days):
            day = today + timedelta(days=offset)
            for x in await headsup.conflicts(day):
                found.append({"date": day.isoformat(), "kind": x["kind"], "text": x["text"]})
        return {"conflicts": found, "days_checked": days,
                "note": "Calendar overlaps, events during flights, tight connections and deadlines on travel days. "
                        "Empty means the calendar is clean."}

    registry.register(Tool("conflict_radar", "Check the calendar for clashes in the next few days: two events "
                                             "overlapping, something booked during a flight, a tight connection, a "
                                             "deadline on a travel day. Use for \"any conflicts this week?\" or "
                                             "before agreeing to a time.",
                           obj_schema({"days": {"type": "integer", "description": "how many days ahead, 1-14 (default 7)"}}),
                           conflict_radar, category="info", timeout_s=30))
