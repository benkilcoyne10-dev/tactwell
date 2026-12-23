"""Local weather from Open-Meteo (free, no API key). Only town-level coordinates are sent; results are
cached for 15 minutes so the HUD, briefing and ambient display share one request."""
from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import date, datetime
from typing import Any

log = logging.getLogger(__name__)

URL = "https://api.open-meteo.com/v1/forecast"
TTL_S = 900
RETRY_S = 120  # after a failed fetch, answer from what's here this long before asking again
STALE_MAX_S = 3 * 3600

# WMO weather codes -> (label, icon)
CODES: dict[int, tuple[str, str]] = {
    0: ("Clear", "sun"), 1: ("Mostly clear", "sun"), 2: ("Partly cloudy", "cloudsun"), 3: ("Overcast", "cloud"),
    45: ("Fog", "fog"), 48: ("Freezing fog", "fog"),
    51: ("Light drizzle", "rain"), 53: ("Drizzle", "rain"), 55: ("Heavy drizzle", "rain"),
    56: ("Freezing drizzle", "rain"), 57: ("Freezing drizzle", "rain"),
    61: ("Light rain", "rain"), 63: ("Rain", "rain"), 65: ("Heavy rain", "rain"),
    66: ("Freezing rain", "rain"), 67: ("Freezing rain", "rain"),
    71: ("Light snow", "snow"), 73: ("Snow", "snow"), 75: ("Heavy snow", "snow"), 77: ("Snow grains", "snow"),
    80: ("Rain showers", "rain"), 81: ("Rain showers", "rain"), 82: ("Heavy showers", "rain"),
    85: ("Snow showers", "snow"), 86: ("Heavy snow showers", "snow"),
    95: ("Thunderstorm", "storm"), 96: ("Thunderstorm, hail", "storm"), 99: ("Thunderstorm, hail", "storm"),
}


def describe(code: int | None) -> tuple[str, str]:
    return CODES.get(int(code) if code is not None else -1, ("—", "cloud"))


def shape(raw: dict[str, Any], hours: int = 12) -> dict[str, Any]:
    """Open-Meteo JSON -> what the HUD needs."""
    cur = raw.get("current") or {}
    label, icon = describe(cur.get("weather_code"))
    hourly = raw.get("hourly") or {}
    times = hourly.get("time") or []
    now_key = str(cur.get("time") or "")[:13]
    start = next((i for i, t in enumerate(times) if str(t)[:13] >= now_key), 0)
    hours_out = []
    for i in range(start, min(start + hours, len(times))):
        h_label, h_icon = describe((hourly.get("weather_code") or [None])[i])
        hours_out.append({"time": times[i], "temp_f": (hourly.get("temperature_2m") or [None])[i],
                          "precip_pct": (hourly.get("precipitation_probability") or [None])[i],
                          "wind_mph": (hourly.get("wind_speed_10m") or [None] * (i + 1))[i],
                          "label": h_label, "icon": h_icon})
    daily = raw.get("daily") or {}
    days = []
    for i, day in enumerate(daily.get("time") or []):
        if str(day) < now_key[:10]:  # yesterday is fetched only for its evening snow: days[0] stays today
            continue
        d_label, d_icon = describe((daily.get("weather_code") or [None])[i])
        days.append({"date": day, "high_f": (daily.get("temperature_2m_max") or [None])[i],
                     "low_f": (daily.get("temperature_2m_min") or [None])[i],
                     "precip_pct": (daily.get("precipitation_probability_max") or [None])[i],
                     "sunrise": (daily.get("sunrise") or [None])[i], "sunset": (daily.get("sunset") or [None])[i],
                     "wind_mph": (daily.get("wind_speed_10m_max") or [None] * (i + 1))[i],
                     "snow_in": (daily.get("snowfall_sum") or [None] * (i + 1))[i],
                     "label": d_label, "icon": d_icon})
    return {"available": True,
            "now": {"temp_f": cur.get("temperature_2m"), "feels_f": cur.get("apparent_temperature"),
                    "wind_mph": cur.get("wind_speed_10m"), "label": label, "icon": icon, "time": cur.get("time")},
            "hours": hours_out, "days": days[:5], "snow_nights": snow_nights(hourly, now_key),
            "cold_nights": cold_nights(hourly, now_key)}


NIGHT_FROM, NIGHT_TO = 18, 10  # "overnight" = 6 PM until 10 AM the next morning, when the drive matters
SNOW_IN = 3.0  # inches overnight that change the morning (clear the drive, leave earlier); less is flurries


def snow_nights(hourly: dict[str, Any], now_key: str = "") -> list[dict[str, Any]]:
    """Snowfall (inches) per night from the hourly forecast, for the night under way and the next two:
    [{'night_of': '2026-12-03', 'total_in': 4.2, 'first': '...T22:00', 'last': '...T05:00'}]. Nights that end
    before ``now_key`` drop out; a night with no snow still appears with 0 so callers can tell 'none' from
    'no data'. Empty when the forecast carries no snowfall field at all."""
    from datetime import datetime, timedelta

    times = hourly.get("time") or []
    snow = hourly.get("snowfall")
    if not times or not snow:
        return []
    nights: dict[str, dict[str, Any]] = {}
    for i, t in enumerate(times):
        if i >= len(snow):
            break
        try:
            at = datetime.fromisoformat(str(t))
        except ValueError:
            continue
        if NIGHT_TO <= at.hour < NIGHT_FROM:
            continue
        night = (at.date() if at.hour >= NIGHT_FROM else at.date() - timedelta(days=1)).isoformat()
        end = datetime.fromisoformat(night) + timedelta(days=1, hours=NIGHT_TO)
        if now_key and end.isoformat()[:13] <= now_key:
            continue
        n = nights.setdefault(night, {"night_of": night, "total_in": 0.0, "first": "", "last": ""})
        amount = float(snow[i] or 0)
        if amount > 0:
            n["total_in"] += amount
            n["first"] = n["first"] or str(t)
            n["last"] = str(t)
    out = [dict(n, total_in=round(n["total_in"], 1)) for n in nights.values()]
    return sorted(out, key=lambda n: n["night_of"])[:3]


def cold_nights(hourly: dict[str, Any], now_key: str = "") -> list[dict[str, Any]]:
    """The coldest hour still ahead in each night (6 PM to 10 AM), with that night's strongest wind. A day's low
    is usually before dawn, so it can't say which night is the cold one."""
    from datetime import datetime, timedelta

    times = hourly.get("time") or []
    temps, winds = hourly.get("temperature_2m") or [], hourly.get("wind_speed_10m") or []
    nights: dict[str, dict[str, Any]] = {}
    for i, t in enumerate(times[:len(temps)]):
        try:
            at = datetime.fromisoformat(str(t))
        except ValueError:
            continue
        if NIGHT_TO <= at.hour < NIGHT_FROM or temps[i] is None or str(t)[:13] < now_key:
            continue
        night = (at.date() if at.hour >= NIGHT_FROM else at.date() - timedelta(days=1)).isoformat()
        n = nights.setdefault(night, {"night_of": night, "low_f": temps[i], "wind_mph": None})
        n["low_f"] = min(n["low_f"], temps[i])
        if i < len(winds) and winds[i] is not None:
            n["wind_mph"] = max(n["wind_mph"] or 0, winds[i])
    return sorted(nights.values(), key=lambda n: n["night_of"])[:3]


_DAY = r"(?: (?P<day>today|tomorrow))?"
_NOW = re.compile(rf"^(?:(?:what|how)(?:'s| is) the weather(?: like)?(?: outside)?{_DAY}(?: right now| now| outside)?"
                  r"|(?:what(?:'s| is) the temperature|what(?:'s| is) the temp|how (?:cold|warm|hot) is it) (?:outside|out)"
                  r"(?: right now| now)?)$", re.I)
_WET = re.compile(rf"^(?:will it|is it going to|is it gonna) (?P<what>rain|snow){_DAY}$", re.I)
_WEEK = re.compile(r"^(?:will it|is it going to|is it gonna) (?P<what>rain|snow) (?:at all )?this week$", re.I)

_SUN = re.compile(r"^(?:what time is|when is|when's|what time's) (?:the )?(?P<sun>sunrise|sunset)"
                  rf"{_DAY}$|^what time does the sun (?P<does>rise|set|come up|go down){_DAY.replace('day>', 'day2>')}$", re.I)

_UNTIL = re.compile(r"^how (?:long|much time) (?:is it )?(?:until|till|til|to|before) (?:the )?(?P<sun>sunrise|sunset)$", re.I)
_LIGHT = re.compile(r"^how (?:much|long) (?:day ?light|light) (?:is |do (?:i|we) have |have (?:i|we) got )?"
                    r"(?:is )?left(?: today)?$", re.I)

# "is it dark out", "when does it get dark"
_DARK = re.compile(r"^is it (?P<ask>dark|light) (?:out|outside)(?: yet| now| right now)?$", re.I)
_GETS = re.compile(r"^(?:when|what time) (?:does|will) it (?:get|be) (?P<ask>dark|light)(?: out| outside)?"
                   r"(?: today| tonight)?$", re.I)


def _asks(text: str) -> bool:
    return bool(_NOW.match(text) or _WET.match(text) or _WEEK.match(text) or _SUN.match(text) or _UNTIL.match(text)
                or _LIGHT.match(text) or _DARK.match(text) or _GETS.match(text))


def _week(data: dict[str, Any], what: str) -> str | None:
    """"Will it rain this week": the wet days in the forecast held, naming how far it reaches."""
    days = data.get("days") or []
    key = "snow_in" if what == "snow" else "precip_pct"
    if len(days) < 2 or any(d.get(key) is None or not d.get("date") for d in days):
        return None
    hits = []
    for i, d in enumerate(days):
        if d[key] and (what == "snow" or d[key] >= 40):
            name = "today" if i == 0 else date.fromisoformat(str(d["date"])).strftime("%A")
            hits.append(f"{name} {d[key]:g} inches" if what == "snow" else f"{name} {round(d[key])}%")
    old = " That reading is a while old." if data.get("stale") else ""
    if not hits:
        none = "No snow" if what == "snow" else "No day above a 40% chance of rain or snow"
        return f"{none} in the next {len(days)} days.{old}"
    head = "Snow" if what == "snow" else "Chance of rain or snow"
    return f"{head} in the next {len(days)} days: {', '.join(hits)}.{old}"


def _until(data: dict[str, Any], what: str, now: datetime) -> str | None:
    """Time left to the next sunrise or sunset in the forecast held: today's, else tomorrow's."""
    for day in (data.get("days") or [])[:2]:
        if not day.get(what):
            return None
        left = int((datetime.fromisoformat(str(day[what])) - now).total_seconds() // 60)
        if left > 0:
            hours, mins = divmod(left, 60)
            parts = [f"{n} {unit}{'s' if n != 1 else ''}" for n, unit in ((hours, "hour"), (mins, "minute")) if n]
            return f"{what.capitalize()} is in {' and '.join(parts)}."
    return None


def _light(data: dict[str, Any], now: datetime) -> str | None:
    """Daylight left today, or that the sun is down and how long until it's up."""
    day = (data.get("days") or [{}])[0]
    if not day.get("sunrise") or not day.get("sunset"):
        return None
    if datetime.fromisoformat(str(day["sunrise"])) <= now < datetime.fromisoformat(str(day["sunset"])):
        return _until(data, "sunset", now)
    up = _until(data, "sunrise", now)
    return f"The sun is down. {up}" if up else None


def _sky(data: dict[str, Any], text: str, now: datetime) -> str | None:
    """Daylight left, dark or light now, and when that changes, all from the forecast's sun times."""
    if gets := _GETS.match(text):
        return _until(data, "sunset" if gets.group("ask").lower() == "dark" else "sunrise", now)
    light = _light(data, now)
    if light is None or not (dark := _DARK.match(text)):
        return light
    down = light.startswith("The sun is down. ")
    yes = down == (dark.group("ask").lower() == "dark")
    return f"{'Yes' if yes else 'No'}. {light}"


def said(data: dict[str, Any], text: str, at: datetime | None = None) -> str | None:
    """"What's the weather", "will it snow tomorrow": the reply from a fetched forecast, or None for the model."""
    if (until := _UNTIL.match(text)) and data.get("available"):
        left = _until(data, until.group("sun").lower(), at or datetime.now())
        return f"{left} That forecast is a while old." if left and data.get("stale") else left
    if (_LIGHT.match(text) or _DARK.match(text) or _GETS.match(text)) and data.get("available"):
        light = _sky(data, text, at or datetime.now())
        return f"{light} That forecast is a while old." if light and data.get("stale") else light
    now_ask, wet = _NOW.match(text), _WET.match(text)
    sun, week = _SUN.match(text), _WEEK.match(text)
    if week and data.get("available"):
        return _week(data, week.group("what").lower())
    if not (now_ask or wet or sun) or not data.get("available"):
        return None
    when = ((wet or now_ask or sun).group("day") or (sun and sun.group("day2")) or "").lower()
    days = data.get("days") or []
    i = 1 if when == "tomorrow" else 0
    if len(days) <= i:
        return None
    day, name = days[i], "Tomorrow" if i else "Today"
    old = " That reading is a while old." if data.get("stale") else ""
    if sun:
        key = "sunrise" if (sun.group("sun") or sun.group("does")).lower() in ("sunrise", "rise", "come up") else "sunset"
        clock = str(day.get(key) or "")[11:16]  # "2026-12-13T16:14", already home time
        if not clock:
            return None
        hour, minute = int(clock[:2]), clock[3:]
        return f"{key.capitalize()} {name.lower()} is {hour % 12 or 12}:{minute} {'PM' if hour >= 12 else 'AM'}."
    pct, label = day.get("precip_pct"), str(day.get("label") or "").lower()
    if wet:
        if wet.group("what").lower() == "snow":
            inches = day.get("snow_in")
            if inches is None:
                return None
            if inches:
                return f"{name}: {inches:g} inches of snow forecast.{old}"
            return f"No snow in {name.lower()}'s forecast.{old}"
        if pct is None:
            return None
        return f"{name}: {round(pct)}% chance of rain or snow, {label}.{old}"
    high, low = day.get("high_f"), day.get("low_f")
    if high is None or low is None:
        return None
    if i:
        chance = f", {round(pct)}% chance of rain or snow" if pct and pct >= 20 else ""
        return f"Tomorrow: {label}, high {round(high)}, low {round(low)}{chance}.{old}"
    now = data.get("now") or {}
    temp, feels = now.get("temp_f"), now.get("feels_f")
    if temp is None:
        return None
    felt = f", feels like {round(feels)}" if feels is not None and abs(feels - temp) >= 4 else ""
    return (f"{round(temp)} degrees and {str(now.get('label') or '').lower()}{felt}. "
            f"High {round(high)}, low {round(low)}.{old}")


class Weather:
    def __init__(self, lat: str, lon: str, timezone: str = "auto", session_factory: Any = None,
                 hours: int = 12) -> None:
        self.lat, self.lon, self.timezone = lat, lon, timezone or "auto"
        self.hours = hours  # how far ahead the hourly list goes (airports on a trip look 2 days out)
        self._session_factory = session_factory
        self._cache: tuple[float, dict[str, Any]] | None = None
        self._lock = asyncio.Lock()
        self._failed: tuple[float, str] | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.lat and self.lon)

    async def get(self) -> dict[str, Any]:
        if not self.enabled:
            return {"available": False, "reason": "your town isn't set (the WEATHER_LAT and WEATHER_LON lines in .env)"}
        async with self._lock:
            if self._cache and time.time() - self._cache[0] < TTL_S:
                return self._cache[1]
            if self._failed and time.time() - self._failed[0] < RETRY_S:
                return self._fallback(self._failed[1])
            params = {
                "latitude": self.lat, "longitude": self.lon, "timezone": self.timezone,
                "temperature_unit": "fahrenheit", "wind_speed_unit": "mph", "precipitation_unit": "inch",
                "forecast_days": 5, "past_days": 1,  # after midnight, last evening's snow is yesterday's
                "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
                "hourly": "temperature_2m,weather_code,precipitation_probability,snowfall,wind_speed_10m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,"
                         "sunrise,sunset,wind_speed_10m_max,snowfall_sum",
            }
            try:
                import aiohttp

                factory = self._session_factory or (lambda: aiohttp.ClientSession(
                    timeout=aiohttp.ClientTimeout(total=10), headers={"User-Agent": "basil-home-assistant"}))
                async with factory() as session:
                    async with session.get(URL, params=params) as resp:
                        resp.raise_for_status()
                        raw = await resp.json()
                data = shape(raw, self.hours)
            except Exception as exc:  # noqa: BLE001
                log.warning("weather unavailable: %s", exc)
                self._failed = (time.time(), type(exc).__name__)
                return self._fallback(self._failed[1])
            self._cache = (time.time(), data)
            return data

    async def instant(self, t: str, person: bool) -> tuple[str, str] | None:
        if not _asks(t):
            return None
        reply = said(await self.get(), t)
        return (reply, "weather") if reply else None

    def _fallback(self, reason: str) -> dict[str, Any]:
        now = time.time()  # an old copy stands in for a few hours, never past midnight (days[0] is "today")
        if self._cache and now - self._cache[0] < STALE_MAX_S \
                and date.fromtimestamp(self._cache[0]) == date.fromtimestamp(now):
            return {**self._cache[1], "stale": True}
        return {"available": False, "reason": reason}


def register_weather_tools(registry: Any, weather: Weather) -> None:
    """The local forecast as a tool, so "what's it like out?" is one fast, cached call instead of a slow
    and often stale web search."""
    from ..skills.registry import Tool, obj_schema

    async def local_weather(a: dict[str, Any], c: Any) -> Any:
        data = await weather.get()
        if not data.get("available"):
            return data
        # trim to what's worth saying: now, the next 12 hours, and 5 days
        return {"now": data["now"], "next_hours": [{k: h[k] for k in ("time", "temp_f", "precip_pct", "label")}
                                                   for h in data.get("hours", [])],
                "days": [{k: d.get(k) for k in ("date", "high_f", "low_f", "precip_pct", "snow_in", "label",
                                                 "sunrise", "sunset")}
                         for d in data.get("days", [])],
                "snow_overnight": [n for n in data.get("snow_nights", []) if n.get("total_in")],
                "units": "°F, mph", "stale": bool(data.get("stale")), "where": "home"}

    registry.register(Tool("local_weather", "Current weather, the next 12 hours and a 5-day forecast at home. "
                                            "Use this for any weather question about home instead of searching.",
                           obj_schema(), local_weather, category="info", timeout_s=20))
