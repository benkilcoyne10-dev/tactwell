"""Greetings that know the day: one kind, most important first, from real data only."""
from __future__ import annotations

from datetime import date
from typing import Any

from basil.cos.daykind import day_kind, deadlines_today
from tests.conftest import CHICAGO

FRI = date(2026, 11, 27)
FLIGHT = [{"title": "Flight to Chicago (AA 4482)", "start": "2026-11-27T17:33:00-06:00", "end": "2026-11-27T19:52:00-06:00"}]


def test_each_kind() -> None:
    assert day_kind(FRI, events=FLIGHT, tz=CHICAGO) == {"key": "travel", "text": "Travel day."}
    assert day_kind(date(2026, 12, 1), moved_in="2026-12-01") == {"key": "move_in", "text": "Move-in day."}
    assert day_kind(date(2026, 12, 4), deadlines=["Ask the clerk"]) == {"key": "deadline", "text": "Deadline day."}
    assert day_kind(FRI) == {"key": "friday", "text": "Friday."}
    assert day_kind(date(2026, 12, 1)) is None  # an ordinary Tuesday: no label
    assert day_kind(date(2027, 3, 9), birthday="03-09", events=FLIGHT) == {"key": "birthday", "text": "Happy birthday."}


def test_the_order_and_what_doesnt_count() -> None:
    assert day_kind(FRI, events=FLIGHT, tz=CHICAGO, deadlines=["x"])["key"] == "travel"  # travel outranks a deadline
    yesterday = [{**FLIGHT[0], "start": "2026-11-26T17:33:00-06:00"}]
    assert day_kind(FRI, events=yesterday, tz=CHICAGO)["key"] == "friday"  # yesterday's flight isn't today's
    trip = [{"title": "Flight home", "start": "2026-11-27", "end": "2026-11-28", "all_day": True}]
    assert day_kind(FRI, events=trip, tz=CHICAGO)["key"] == "friday"  # an all-day note isn't a flight
    meeting = [{"title": "Fly fishing club", "start": "2026-11-27T10:00:00-06:00"}]
    assert day_kind(FRI, events=meeting, tz=CHICAGO)["key"] == "friday"


def test_deadlines_today() -> None:
    class Fresh:
        available = True

        def open_items(self) -> list[dict[str, Any]]:
            return [{"title": "Ask the clerk", "due": "2026-12-04"}, {"title": "Later", "due": "2026-12-09"}]

    class Dates:
        def upcoming(self, days: int) -> list[dict[str, Any]]:
            return [{"date": "2026-12-04", "title": "Application papers due"}]

    assert deadlines_today(date(2026, 12, 4), Fresh(), Dates()) == ["Application papers due", "Ask the clerk"]
    assert deadlines_today(FRI, Fresh(), Dates()) == []
