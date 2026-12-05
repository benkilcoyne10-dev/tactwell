"""Week capacity: booked against free waking hours per day, overlaps once, deadlines on their day."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from basil.clock import Clock
from basil.cos.capacity import WeekCapacity, booked_minutes, day_capacity
from tests.conftest import CHICAGO

FRI = date(2026, 11, 27)
EVENTS = [
    {"title": "Meditate", "start": "2026-11-27T09:40:00-06:00", "end": "2026-11-27T09:50:00-06:00"},
    {"title": "Flight to Chicago", "start": "2026-11-27T17:33:00-06:00", "end": "2026-11-27T19:52:00-06:00"},
    {"title": "Overlapping call", "start": "2026-11-27T19:00:00-06:00", "end": "2026-11-27T20:00:00-06:00"},
    {"title": "Flight home", "start": "2026-11-27T23:00:00-06:00", "end": "2026-11-28T00:16:00-06:00"},
    {"title": "Early start", "start": "2026-11-28T06:30:00-06:00", "end": "2026-11-28T09:00:00-06:00"},
    {"title": "Move help", "start": "2026-11-28", "end": "2026-12-01", "all_day": True},
]


def test_hour_math() -> None:
    # 10 min, then the 5:33 PM flight from leaving for the airport (3:03) through the 7-8 PM call, merged
    # (4 h 57 m), and the 11 PM flight's trip to the airport from 8:30 (30 min inside 8 AM-9 PM)
    assert booked_minutes(FRI, EVENTS, CHICAGO) == 10 + 297 + 30
    # Saturday: only 8:00-9:00 of the early start counts; the all-day move doesn't book hours
    assert booked_minutes(date(2026, 11, 28), EVENTS, CHICAGO) == 60
    day = day_capacity(FRI, EVENTS, CHICAGO)
    assert day["waking_min"] == 780 and day["free_min"] == 780 - 337
    assert [b["start"] for b in day["blocks"]] == ["8 AM", "9:50 AM", "8 PM"]  # in order, 30 min or more
    assert day["blocks"][1] == {"start": "9:50 AM", "end": "3:03 PM", "minutes": 313}


def test_today_counts_free_blocks_from_now() -> None:
    now = datetime(2026, 11, 27, 12, 0, tzinfo=CHICAGO)
    day = day_capacity(FRI, EVENTS, CHICAGO, now)
    assert day["today"] and day["blocks"][0] == {"start": "12 PM", "end": "3:03 PM", "minutes": 183}
    assert day["free_min"] == 780 - 337  # the bar is the whole day; the blocks are what's left


class Cal:
    name = "google"

    async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
        return EVENTS


class Fresh:
    available = True

    def open_items(self) -> list[dict[str, Any]]:
        return [{"title": "Ask the clerk", "due": "2026-12-01"}, {"title": "Later", "due": "2026-12-20"}]


class Dates:
    def upcoming(self, days: int) -> list[dict[str, Any]]:
        return [{"date": "2026-12-01", "title": "Application papers can circulate"}]


async def test_the_week_with_deadlines_and_never_the_demo() -> None:
    c = Clock("America/Chicago")
    c.freeze(datetime(2026, 11, 27, 9, 0, tzinfo=CHICAGO))
    week = await WeekCapacity(c, Cal(), Fresh(), None, Dates()).week()
    assert week["available"] and len(week["days"]) == 7
    tue = week["days"][4]
    assert tue["label"] == "Tue" and [d["title"] for d in tue["deadlines"]] == ["Ask the clerk", "Application papers can circulate"]
    assert week["roomiest"] != "2026-11-27"  # today never counts as "the roomiest day ahead"

    class Demo(Cal):
        name = "fixture"

    assert (await WeekCapacity(c, Demo()).week())["available"] is False
