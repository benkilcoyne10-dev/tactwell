"""The evening look-ahead names the place, and on a travel day uses the landing airport's forecast at landing time."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from basil.clock import Clock
from basil.cos.headsup import HeadsUp

CHI = ZoneInfo("America/Chicago")


class HomeWeather:
    enabled = True

    async def get(self):
        return {"available": True, "now": {}, "hours": [],
                "days": [{"date": "2026-12-02", "high_f": 31.4, "low_f": 20, "label": "Snow showers",
                          "precip_pct": 70}]}


class AirportWeather:
    def __init__(self, hours, available=True):
        self.data = {"available": available, "hours": hours}
        self.calls = 0

    async def get(self):
        self.calls += 1
        return self.data


class Google:
    def __init__(self, events):
        self._events = events

    async def events(self, start, end):
        return [dict(e) for e in self._events]


def at_evening():
    c = Clock("America/Chicago")
    c.freeze(datetime(2026, 12, 1, 20, 31, tzinfo=CHI))
    return c


async def test_home_day_names_the_place(db):
    hu = HeadsUp(at_evening(), db, HomeWeather(), Google([]))
    hu.home_place = "Springfield"
    assert await hu.evening() == "Springfield: 31 and snow showers, 70% chance."


async def test_travel_day_uses_landing_airport_at_landing_hour(db):
    events = [
        {"id": "a", "title": "Flight to Chicago O'Hare (UA 101)", "location": "Springfield SGF",
         "start": "2026-12-02T08:00:00-06:00", "end": "2026-12-02T09:05:00-06:00"},
        {"id": "b", "title": "Flight to Denver (DL 202)", "location": "Chicago O'Hare",
         "start": "2026-12-02T17:00:00-06:00", "end": "2026-12-02T19:10:00-06:00"},
    ]
    msp = AirportWeather([{"time": "2026-12-02T18:00", "temp_f": 30, "label": "Overcast"},
                          {"time": "2026-12-02T19:00", "temp_f": 24.4, "label": "Light snow", "precip_pct": 60}])
    asked = []
    hu = HeadsUp(at_evening(), db, HomeWeather(), Google(events))
    hu.home_place = "Springfield"
    hu.airport_weather_factory = lambda code: asked.append(code) or msp
    said = await hu.evening()
    assert "Landing in Denver around 7:10 PM: 24 and light snow, 60% chance." in said
    assert "Springfield:" not in said  # home's high isn't where he'll be
    assert asked == ["DEN"]  # only the final landing, not the connection


async def test_named_airport_reads_at_and_calm_weather_has_no_chance(db):
    events = [{"id": "a", "title": "Flight to O'Hare (AA 4482)", "location": "Denver DEN",
               "start": "2026-12-02T12:00:00-06:00", "end": "2026-12-02T13:45:00-06:00"}]
    ord_wx = AirportWeather([{"time": "2026-12-02T13:00", "temp_f": 41, "label": "Overcast", "precip_pct": 10}])
    hu = HeadsUp(at_evening(), db, None, Google(events))
    hu.home_place = "Springfield"
    hu.airport_weather_factory = lambda code: ord_wx
    assert "Landing at O'Hare around 1:45 PM: 41 and overcast." in await hu.evening()


async def test_falls_back_to_home_when_landing_hour_is_unknown(db):
    no_end = [{"id": "a", "title": "Flight to Denver (DL 202)", "start": "2026-12-02T17:00:00-06:00"}]
    hu = HeadsUp(at_evening(), db, HomeWeather(), Google(no_end))
    hu.home_place = "Springfield"
    hu.airport_weather_factory = lambda code: AirportWeather([])
    assert "Springfield: 31 and snow showers" in await hu.evening()

    with_end = [dict(no_end[0], end="2026-12-02T19:10:00-06:00")]
    down = HeadsUp(at_evening(), db, HomeWeather(), Google(with_end))
    down.home_place = "Springfield"
    down.airport_weather_factory = lambda code: AirportWeather([], available=False)
    assert "Springfield: 31 and snow showers" in await down.evening()


async def test_landing_the_day_after_tomorrow_is_ignored(db):
    events = [{"id": "a", "title": "Flight to Denver (DL 202)", "start": "2026-12-02T23:00:00-06:00",
               "end": "2026-12-03T00:30:00-06:00"}]
    hu = HeadsUp(at_evening(), db, HomeWeather(), Google(events))
    hu.home_place = "Springfield"
    hu.airport_weather_factory = lambda code: AirportWeather([{"time": "2026-12-03T00:00", "temp_f": 10,
                                                                "label": "Clear"}])
    said = await hu.evening()
    assert "Landing" not in said and "Springfield: 31" in said
