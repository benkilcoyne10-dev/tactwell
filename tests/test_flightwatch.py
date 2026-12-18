"""Live flight status: FlightStats page data parsed, a baseline that says nothing, changes pushed once."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from basil.cos import flightwatch as fw
from basil.skills.registry import ToolContext, ToolRegistry

CHI = ZoneInfo("America/Chicago")


def page(gate: str = "L27", delay: int = 0, status: str = "Scheduled", est: str = "2026-11-27T23:00:00.000",
         canceled: bool = False) -> str:
    flight = {"departureAirport": {"iata": "ORD", "gate": gate, "terminal": "3"},
              "arrivalAirport": {"iata": "SGF", "gate": None, "terminal": None},
              "status": {"status": status, "delay": {"departure": {"minutes": delay}}},
              "flightNote": {"canceled": canceled},
              "schedule": {"scheduledDeparture": "2026-11-27T23:00:00.000", "estimatedActualDeparture": est,
                           "estimatedActualArrival": "2026-11-28T00:16:00.000"}}
    data = {"props": {"initialState": {"flightTracker": {"flight": flight}}}, "note": "a } inside a string"}
    return "<html><script>__NEXT_DATA__ = " + json.dumps(data) + ";__NEXT_LOADED_PAGES__=[];</script></html>"


def test_the_page_data_is_parsed() -> None:
    f = fw.parse_flight(fw.next_data(page()))
    assert f is not None and (f["from"], f["to"], f["dep_gate"], f["dep_terminal"]) == ("ORD", "SGF", "L27", "3")
    assert f["delay_min"] == 0 and not f["canceled"]
    assert fw.parse_flight({"props": {"initialState": {"flightTracker": {}}}}) is None  # no single flight: silent
    with pytest.raises(ValueError):
        fw.next_data("<html>nothing here</html>")


def test_changes_say_only_what_moved() -> None:
    base = fw.parse_flight(fw.next_data(page()))
    assert base is not None
    assert fw.changes("AA 3527", None, base) == []  # the first look is the baseline
    moved = fw.parse_flight(fw.next_data(page(gate="L5")))
    assert fw.changes("AA 3527", base, moved) == ["AA 3527 gate change: now L5, Terminal 3 (was L27)."]
    late = fw.parse_flight(fw.next_data(page(delay=40, est="2026-11-27T23:40:00.000")))
    assert fw.changes("AA 3527", base, late) == ["AA 3527 now leaves 11:40 PM (40 min late)."]
    assert fw.changes("AA 3527", late, base) == ["AA 3527 is back on time, leaving 11:00 PM."]
    small = fw.parse_flight(fw.next_data(page(delay=10)))
    assert fw.changes("AA 3527", base, small) == []  # under 15 minutes isn't news
    gone = fw.parse_flight(fw.next_data(page(status="Cancelled", canceled=True)))
    assert fw.changes("AA 3527", base, gone) == ["AA 3527 is canceled."]


async def test_a_watched_leg_pushes_changes_once(db, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(datetime(2026, 11, 27, 20, 0, tzinfo=CHI))
    legs = [{"code": "AA 3527", "dep": datetime(2026, 11, 27, 23, 0, tzinfo=CHI),
             "arr": datetime(2026, 11, 28, 0, 16, tzinfo=CHI)},
            {"code": "AA 999", "dep": datetime(2026, 12, 20, 9, 0, tzinfo=CHI),  # weeks away: not watched
             "arr": datetime(2026, 12, 20, 11, 0, tzinfo=CHI)},
            {"code": "", "dep": datetime(2026, 11, 27, 22, 0, tzinfo=CHI),  # no flight number: not watched
             "arr": datetime(2026, 11, 27, 23, 0, tzinfo=CHI)}]
    pages = [page(), page(gate="L5"), page(gate="L5")]
    asked: list[str] = []
    pinged: list[str] = []

    async def fetch(url: str) -> str:
        asked.append(url)
        p = pages.pop(0)
        if isinstance(p, Exception):
            raise p
        return p

    async def notify(text: str) -> None:
        pinged.append(text)

    async def get_legs() -> list[dict[str, Any]]:
        return legs

    watch = fw.FlightWatch(db, clock, legs=get_legs, notify=notify, fetch=fetch)
    first = await watch.check()
    assert [f["dep_gate"] for f in first] == ["L27"] and pinged == []
    assert asked == ["https://www.flightstats.com/v2/flight-tracker/AA/3527?year=2026&month=11&date=27"]
    await watch.check()
    assert pinged == ["AA 3527 gate change: now L5, Terminal 3 (was L27)."]
    await watch.check()
    assert len(pinged) == 1  # the same gate again says nothing
    pages.append(RuntimeError("HTTP 429"))
    assert await watch.check() == []  # a failed look waits for the next one
    assert watch.status()[0]["dep_gate"] == "L5"
    clock.freeze(datetime(2026, 11, 28, 2, 0, tzinfo=CHI))  # landed: no longer watched
    assert await watch.check() == [] and len(asked) == 4


async def test_the_tool(db, clock) -> None:  # type: ignore[no-untyped-def]
    async def none() -> list[dict[str, Any]]:
        return []

    reg = ToolRegistry()
    fw.register_flightwatch_tools(reg, fw.FlightWatch(db, clock, legs=none))
    out = json.loads((await reg.execute("flight_status", {"check_now": True}, ToolContext(source="chat"))).content)
    assert out["flights"] == []


async def test_asking_finds_tomorrows_flight(db, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(datetime(2026, 11, 27, 8, 0, tzinfo=CHI))  # 15 hours before departure

    async def legs() -> list[dict[str, Any]]:
        return [{"code": "AA 3527", "dep": datetime(2026, 11, 27, 23, 0, tzinfo=CHI),
                 "arr": datetime(2026, 11, 28, 0, 16, tzinfo=CHI)}]

    async def fetch(url: str) -> str:
        return page()

    watch = fw.FlightWatch(db, clock, legs, None, fetch)
    assert await watch.check() == []  # the timed pass still waits for the 4-hour window
    reg = ToolRegistry()
    fw.register_flightwatch_tools(reg, watch)
    out = json.loads((await reg.execute("flight_status", {}, ToolContext(source="chat"))).content)
    assert [f["dep_gate"] for f in out["flights"]] == ["L27"]


def test_a_first_look_still_tells_a_cancellation_or_a_posted_delay() -> None:
    gone = fw.parse_flight(fw.next_data(page(status="Cancelled", canceled=True)))
    assert fw.changes("AA 3527", None, gone) == ["AA 3527 is canceled."]
    late = fw.parse_flight(fw.next_data(page(delay=120, est="2026-11-28T01:00:00.000")))
    assert fw.changes("AA 3527", None, late) == ["AA 3527 now leaves 1:00 AM (120 min late)."]


async def test_a_delayed_flight_is_watched_past_its_scheduled_arrival(db, clock) -> None:  # type: ignore[no-untyped-def]
    leg = {"code": "AA 3527", "dep": datetime(2026, 11, 27, 23, 0, tzinfo=CHI),
           "arr": datetime(2026, 11, 28, 0, 16, tzinfo=CHI)}

    async def legs() -> list[dict[str, Any]]:
        return [leg]

    async def fetch(url: str) -> str:
        return page(delay=180, est="2026-11-28T02:00:00.000")

    watch = fw.FlightWatch(db, clock, legs, None, fetch)
    clock.freeze(datetime(2026, 11, 27, 22, 0, tzinfo=CHI))
    assert await watch.check()
    clock.freeze(datetime(2026, 11, 28, 2, 30, tzinfo=CHI))  # long past 12:46 AM
    assert await watch.check()
    clock.freeze(datetime(2026, 11, 28, 5, 0, tzinfo=CHI))
    assert await watch.check() == []
