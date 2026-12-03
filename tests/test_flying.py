"""Quiet while flying: hold non-urgent notices during a calendar flight, one summary after landing."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from basil.clock import Clock
from basil.cos.checkins import Notifier
from basil.cos.flying import FlightQuiet, flight_legs
from basil.events import EventBus
from tests.conftest import CHICAGO


def at(h: int, m: int = 0, d: int = 27) -> datetime:
    return datetime(2026, 11, d, h, m, tzinfo=CHICAGO)


TRIP = [
    {"title": "Flight to Chicago O'Hare (AA 4482)", "start": at(17, 33).isoformat(), "end": at(19, 0).isoformat()},
    {"title": "Flight to Springfield (UA 4410)", "start": at(22, 8).isoformat(), "end": at(23, 0).isoformat()},
    {"title": "Dinner", "start": at(12).isoformat(), "end": at(13).isoformat()},
    {"title": "Fly fishing trip", "start": "2026-11-28", "end": "2026-11-29", "all_day": True},
]


class Cal:
    def __init__(self, name: str = "google", events: list[dict[str, Any]] | None = None) -> None:
        self.name = name
        self.events_list = TRIP if events is None else events
        self.calls = 0

    async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
        self.calls += 1
        return self.events_list


class Clocked:
    def __init__(self, moment: datetime) -> None:
        self.clock = Clock("America/Chicago")
        self.clock.freeze(moment)
        self.t = moment.timestamp()

    def set(self, moment: datetime) -> None:
        self.clock.freeze(moment)
        self.t = moment.timestamp()


def _setup(db: Any, moment: datetime, cal: Any = None) -> tuple[Notifier, FlightQuiet, Clocked]:
    c = Clocked(moment)
    notifier = Notifier(db, EventBus(), c.clock, None, "23:30", "06:00")
    flight = FlightQuiet(db, c.clock, cal if cal is not None else Cal(), notifier, time_fn=lambda: c.t)
    notifier.flight = flight
    return notifier, flight, c


def test_legs_skip_all_day_and_non_flights() -> None:
    legs = flight_legs(TRIP, CHICAGO)
    assert [l["code"] for l in legs] == ["AA 4482", "UA 4410"]


def test_fly_fishing_is_not_a_flight() -> None:
    from basil.integrations.airports import FLIGHT_RE

    assert not FLIGHT_RE.search("Fly fishing with Dad")
    for title in ("Fly home", "Fly to Denver", "Fly DEN to SGF", "Flight to Springfield", "Flying out", "DL 1432"):
        assert FLIGHT_RE.search(title), title


async def test_held_in_the_air_then_one_summary_after_landing(db, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    notifier, flight, c = _setup(db, at(18, 0))
    import basil.cos.checkins as checkins

    monkeypatch.setattr(checkins.time, "time", lambda: c.t)  # notices are stamped with the wall clock
    note = await notifier.notify("package", "Router moved to Saturday.", speak=False)
    assert note["held_for_quiet"]
    await notifier.notify("package", "Router moved to Saturday.", speak=False)  # a repeat folds into one line
    await notifier.notify("headsup", "Snow in Springfield from 9 PM, 2 to 4 in.", speak=False)
    urgent = await notifier.notify("alarm", "Garage open at home", urgent=True, speak=False)
    assert not urgent["held_for_quiet"]
    assert await flight.tick() is None  # still in the air

    c.set(at(19, 5))
    assert not notifier.flying()
    summary = await flight.tick()
    assert summary is not None and summary["kind"] == "flight" and not summary["held_for_quiet"]
    assert summary["text"] == "While you were flying (AA 4482): Router moved to Saturday.; Snow in Springfield from 9 PM, 2 to 4 in."
    assert db.one("SELECT COUNT(*) AS n FROM notifications WHERE held_for_quiet=1 AND seen=0")["n"] == 0
    assert await flight.tick() is None  # once per leg


async def test_no_summary_when_nothing_was_held(db) -> None:  # type: ignore[no-untyped-def]
    notifier, flight, c = _setup(db, at(19, 30))
    await flight.refresh(force=True)
    assert await flight.tick() is None


async def test_fixture_calendar_never_counts(db) -> None:  # type: ignore[no-untyped-def]
    notifier, flight, _ = _setup(db, at(18, 0), cal=Cal(name="fixture"))
    note = await notifier.notify("package", "Router moved to Saturday.", speak=False)
    assert not note["held_for_quiet"] and not notifier.flying()


async def test_calendar_is_fetched_at_most_every_15_minutes(db) -> None:  # type: ignore[no-untyped-def]
    cal = Cal()
    notifier, flight, c = _setup(db, at(16, 0), cal=cal)
    await notifier.notify("note", "one", speak=False)
    await notifier.notify("note", "two", speak=False)
    assert cal.calls == 1
    c.set(at(16, 20))
    await notifier.notify("note", "three", speak=False)
    assert cal.calls == 2


async def test_app_context_says_he_is_flying(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        basil.flight.legs = flight_legs([{"title": "Flight to Chicago (AA 1)", "start": "2026-11-26T09:30:00-06:00",
                                          "end": "2026-11-26T11:00:00-06:00"}], CHICAGO)
        assert basil.notifier.flying()
        assert "on a flight right now" in await basil._context("hi", "chat", None)
    finally:
        await basil.stop()
