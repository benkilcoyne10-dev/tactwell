"""Sunrise and sunset for a day and a place, from the NOAA formula (about a minute off at most, standard library).

Without a location the app has no way to know when it gets dark, so ``dark_window`` falls back to 6 PM to 7 AM and
the rule's text says so (``FALLBACK_TEXT``)."""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone, tzinfo

FALLBACK_RISE, FALLBACK_SET = time(7, 0), time(18, 0)  # when the location isn't set
FALLBACK_TEXT = "Your town isn't set (BASIL_WEATHER_LAT and BASIL_WEATHER_LON), so dark means 6 PM to 7 AM."


def _minutes_utc(day: date, lat: float, lon: float, rising: bool) -> float | None:
    n = day.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g)
                       - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    phi = math.radians(lat)
    x = math.cos(math.radians(90.833)) / (math.cos(phi) * math.cos(decl)) - math.tan(phi) * math.tan(decl)
    if not -1 <= x <= 1:
        return None  # the sun doesn't rise or doesn't set that day
    ha = math.degrees(math.acos(x))
    return 720 - 4 * (lon + ha) - eqtime if rising else 720 - 4 * (lon - ha) - eqtime


def sun_times(day: date, lat: float | None, lon: float | None, tz: tzinfo | None) -> tuple[datetime, datetime] | None:
    """(sunrise, sunset) on ``day`` in ``tz``. None without a location or on a polar day or night."""
    if lat is None or lon is None:
        return None
    zone = tz or timezone.utc
    out = []
    for rising in (True, False):
        m = _minutes_utc(day, lat, lon, rising)
        if m is None:
            return None
        utc = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(minutes=m)
        local = utc.astimezone(zone)
        if local.date() != day:  # far from the zone's meridian: recompute on the local day
            shifted = day + (day - local.date())
            m = _minutes_utc(shifted, lat, lon, rising)
            if m is None:
                return None
            local = (datetime(shifted.year, shifted.month, shifted.day, tzinfo=timezone.utc)
                     + timedelta(minutes=m)).astimezone(zone)
        out.append(local)
    return out[0], out[1]


def sun_event(day: date, which: str, lat: float | None, lon: float | None, tz: tzinfo | None) -> datetime:
    """Sunrise or sunset that day; the fallback clock time when it can't be worked out."""
    times = sun_times(day, lat, lon, tz)
    if times is not None:
        return times[0] if which == "sunrise" else times[1]
    clock = FALLBACK_RISE if which == "sunrise" else FALLBACK_SET
    return datetime.combine(day, clock, tzinfo=tz)


def is_dark(moment: datetime, lat: float | None, lon: float | None) -> bool:
    day = moment.date()
    rise = sun_event(day, "sunrise", lat, lon, moment.tzinfo)
    sets = sun_event(day, "sunset", lat, lon, moment.tzinfo)
    if sun_times(day, lat, lon, moment.tzinfo) is None and lat is not None and lon is not None:
        # a polar day or night: dark when the sun is below the horizon at noon (winter)
        return moment.month in (11, 12, 1) if lat > 0 else moment.month in (5, 6, 7)
    return moment < rise or moment >= sets


def location(lat: str | float | None, lon: str | float | None) -> tuple[float | None, float | None]:
    try:
        a, b = float(str(lat)), float(str(lon))
    except (TypeError, ValueError):
        return None, None
    if not (-90 <= a <= 90 and -180 <= b <= 180):
        return None, None
    return a, b
