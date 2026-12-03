"""Boarding card: the travel card's landing line is the trip's final airport, at the hour he lands."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from basil.clock import Clock
from basil.cos.headsup import HeadsUp

CHI = ZoneInfo("America/Chicago")
TRIP = [
    {"id": "a", "title": "Flight to Chicago (AA 4482)", "location": "Denver DEN",
     "start": "2026-11-27T17:33:00-06:00", "end": "2026-11-27T19:52:00-06:00",
     "description": "American Airlines confirmation IANNRF."},
    {"id": "b", "title": "Flight home: AA 3527 Chicago O'Hare to Springfield", "location": "Chicago O'Hare ORD",
     "start": "2026-11-27T23:00:00-06:00", "end": "2026-11-28T00:16:00-06:00"},
]


class Google:
    def __init__(self, events):
        self._events = events

    async def events(self, start, end):  # like Google: anything that overlaps the window
        out = []
        for e in self._events:
            s, f = datetime.fromisoformat(e["start"]), datetime.fromisoformat(e["end"])
            if s < end and f > start:
                out.append(dict(e))
        return out


class AirportWeather:
    def __init__(self, hours):
        self.data = {"available": True, "hours": hours}

    async def get(self):
        return self.data


def clock_at(day: int, hour: int) -> Clock:
    c = Clock("America/Chicago")
    c.freeze(datetime(2026, 11, day, hour, 0, tzinfo=CHI))
    return c


async def test_the_landing_line_is_the_final_airport_after_midnight(db) -> None:  # type: ignore[no-untyped-def]
    asked: list[str] = []
    springfield = AirportWeather([{"time": "2026-11-28T00:00", "temp_f": 21.2, "label": "Light snow", "precip_pct": 60}])
    hu = HeadsUp(clock_at(27, 8), db, None, Google(TRIP))
    hu.airport_weather_factory = lambda code: asked.append(code) or springfield
    line = await hu.trip_landing()
    assert line.startswith("Landing in") and "12:16 AM" in line and "21 and light snow, 60% chance" in line
    assert asked == ["SGF"]  # Springfield, not the Chicago connection


async def test_no_trip_no_line(db) -> None:  # type: ignore[no-untyped-def]
    hu = HeadsUp(clock_at(27, 8), db, None, Google([]))
    hu.airport_weather_factory = lambda code: AirportWeather([])
    assert await hu.trip_landing() == ""
    assert await HeadsUp(clock_at(27, 8), db, None, None).trip_landing() == ""  # no calendar at all


async def test_the_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        body = await (await client.get("/api/trip/landing")).json()
        assert "line" in body and body["line"] == ""  # the fixture calendar has no flight
    finally:
        await client.close()
        await basil.stop()
