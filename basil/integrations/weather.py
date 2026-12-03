"""Local weather from Open-Meteo (free, no API key). Only town-level coordinates are sent; results are
cached for 15 minutes so the HUD, briefing and ambient display share one request."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

log = logging.getLogger(__name__)

URL = "https://api.open-meteo.com/v1/forecast"
TTL_S = 900
RETRY_S = 120  # after a failed fetch, answer from what's here this long before asking again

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
            return {"available": False, "reason": "set BASIL_WEATHER_LAT and BASIL_WEATHER_LON"}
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

    def _fallback(self, reason: str) -> dict[str, Any]:
        if self._cache:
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
