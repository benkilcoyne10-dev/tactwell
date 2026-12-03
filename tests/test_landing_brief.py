"""Landing brief: ten minutes after the last leg of a trip lands, one note with where, the weather on the
ground and what's next; silent on the phone when it lands in quiet hours; connections keep their summary."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from basil.clock import Clock
from basil.cos.checkins import Notifier
from basil.cos.flying import FlightQuiet, final_leg, flight_legs
from basil.cos.headsup import HeadsUp
from basil.events import EventBus
from tests.conftest import CHICAGO


def at(h: int, m: int = 0, d: int = 27) -> datetime:
    return datetime(2026, 11, d, h, m, tzinfo=CHICAGO)


TRIP = [
    {"title": "Flight to Chicago (AA 4482)", "location": "Denver DEN",
     "start": at(17, 33).isoformat(), "end": at(19, 52).isoformat()},
    {"title": "Flight home: AA 3527 Chicago O'Hare to Springfield", "location": "Chicago O'Hare ORD",
     "start": at(23, 0).isoformat(), "end": at(0, 16, d=28).isoformat()},
    {"title": "Frontier Fiber 1 Gig expert install (free), 8 AM-12 PM window", "start": at(8, 0, d=28).isoformat(),
     "end": at(12, 0, d=28).isoformat()},
]


class Cal:
    name = "google"

    async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
        return [dict(e) for e in TRIP]


class AirportWeather:
    async def get(self) -> dict[str, Any]:
        return {"available": True, "hours": [{"time": "2026-11-28T00:00", "temp_f": 25.6, "label": "Overcast"}]}


class Push:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, title: str, body: str, **kw: Any) -> int:
        self.sent.append({"title": title, "body": body, **kw})
        return 1


class Clocked:
    def __init__(self, moment: datetime) -> None:
        self.clock = Clock("America/Chicago")
        self.set(moment)

    def set(self, moment: datetime) -> None:
        self.clock.freeze(moment)
        self.t = moment.timestamp()


def _setup(db: Any, moment: datetime) -> tuple[Notifier, FlightQuiet, Clocked, Push]:
    c = Clocked(moment)
    notifier = Notifier(db, EventBus(), c.clock, None, "23:30", "06:00")
    flight = FlightQuiet(db, c.clock, Cal(), notifier, time_fn=lambda: c.t)
    notifier.flight = flight
    hu = HeadsUp(c.clock, db, None, Cal())
    hu.airport_weather_factory = lambda code: AirportWeather()
    flight.landing_brief = hu.landing_brief
    flight.push = Push()
    return notifier, flight, c, flight.push


def test_the_last_leg_is_the_one_with_nothing_after_it() -> None:
    legs = flight_legs(TRIP, CHICAGO)
    assert [final_leg(leg, legs) for leg in legs] == [False, True]  # Chicago is a connection
    assert legs[1]["location"] == "Chicago O'Hare ORD"


async def test_brief_ten_minutes_after_the_last_landing_silent_after_midnight(db, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    notifier, flight, c, push = _setup(db, at(23, 30))
    import basil.cos.checkins as checkins

    monkeypatch.setattr(checkins.time, "time", lambda: c.t)
    held = await notifier.notify("package", "Router moved to Saturday.", speak=False)  # held: in the air
    assert held["held_for_quiet"]
    c.set(at(0, 20, d=28))
    assert await flight.tick() is None  # landed four minutes ago: still taxiing
    c.set(at(0, 27, d=28))
    item = await flight.tick()
    assert item is not None and item["kind"] == "flight"
    assert item["text"] == ("Landed in Springfield at 12:16 AM. 26 and overcast on the ground. "
                            "Next: Frontier Fiber 1 Gig expert install (free), 8 AM-12 PM… at 8 AM. "
                            "While you flew: Router moved to Saturday.")
    # 12:27 AM is quiet hours: no sound, but it still reaches the phone, and isn't held again for the morning
    assert push.sent and push.sent[0]["title"] == "Landed" and push.sent[0]["silent"] is True
    assert db.one("SELECT COUNT(*) AS n FROM notifications WHERE held_for_quiet=1 AND seen=0")["n"] == 0
    assert await flight.tick() is None  # once


async def test_the_connection_keeps_its_own_summary(db, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    notifier, flight, c, push = _setup(db, at(18, 0))
    import basil.cos.checkins as checkins

    monkeypatch.setattr(checkins.time, "time", lambda: c.t)
    await notifier.notify("package", "Router moved to Saturday.", speak=False)
    c.set(at(19, 55))
    summary = await flight.tick()
    assert summary is not None and summary["text"].startswith("While you were flying (AA 4482):")
    assert not push.sent  # a daytime connection goes through the normal push path, not the silent one


async def test_daytime_landing_is_an_ordinary_notice(db) -> None:  # type: ignore[no-untyped-def]
    notifier, flight, c, push = _setup(db, at(0, 30, d=28))
    notifier.quiet_start, notifier.quiet_end = "02:00", "03:00"  # not quiet at 12:30 AM in this test
    item = await flight.tick()
    assert item is not None and not item["held_for_quiet"] and item["text"].startswith("Landed in Springfield")
    assert not push.sent  # the regular push (PushService.on_notification) handles it
