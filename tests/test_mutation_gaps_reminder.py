"""Reminders and timers (tools/reminders.py): edges the other tests left open.

Every duration unit, clock times at the ends of their ranges, "tonight" and the twelve-hour rule at its boundary,
weekly and weekday repeats, a repeat missed by more than one period, upcoming() and snooze limits, the scheduler
loop, and the timer and cancel tools.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from basil.skills.registry import ToolContext, ToolRegistry
from basil.tools import reminders as r
from basil.tools.reminders import ReminderService, register_reminder_tools

CHI = ZoneInfo("America/Chicago")
NOW = datetime(2026, 11, 26, 10, 0, tzinfo=CHI)  # a Thursday, as the clock fixture


def test_every_duration_unit() -> None:
    expected = {"s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
                "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
                "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
                "d": 86400, "day": 86400, "days": 86400}
    for unit, seconds in expected.items():
        assert r.parse_duration(f"2 {unit}") == 2 * seconds, unit


def test_clock_times_at_the_ends_of_their_ranges() -> None:
    assert r._clock_time("midnight") == (0, 0)
    assert r._clock_time("noon") == (12, 0)
    assert r._clock_time("1 pm") == (13, 0)
    assert r._clock_time("12 pm") == (12, 0)
    assert r._clock_time("12 am") == (0, 0)
    assert r._clock_time("23:59") == (23, 59)
    assert r._clock_time("13 pm") is None and r._clock_time("24:00") is None


def test_day_parts_and_an_unreadable_night_at_twelve() -> None:
    assert r._plain_day("friday night") == "friday 8 pm"
    assert r._plain_day("friday morning") == "friday 9 am"
    assert r._plain_day("friday night at 12") == "friday night at 12"


def test_an_iso_time_without_a_zone_gets_the_clock_zone() -> None:
    got = r.parse_when("2026-11-27T09:00", NOW)
    assert got.tzinfo is not None and got == datetime(2026, 11, 27, 9, 0, tzinfo=CHI)


def test_in_with_no_or_zero_duration_is_refused() -> None:
    for text in ("in a while", "in 0 minutes"):
        with pytest.raises(ValueError):
            r.parse_when(text, NOW)


def test_tonight_small_hours_are_the_coming_night_and_five_is_the_evening() -> None:
    assert r.parse_when("tonight at 1", NOW) == datetime(2026, 11, 27, 1, 0, tzinfo=CHI)
    assert r.parse_when("tonight at 4", NOW) == datetime(2026, 11, 27, 4, 0, tzinfo=CHI)
    assert r.parse_when("tonight at 5", NOW) == datetime(2026, 11, 26, 17, 0, tzinfo=CHI)


def test_a_bare_hour_exactly_twelve_hours_on_is_the_next_morning() -> None:
    at_nine_pm = datetime(2026, 11, 26, 21, 0, tzinfo=CHI)
    assert r.parse_when("at 9", at_nine_pm) == datetime(2026, 11, 27, 9, 0, tzinfo=CHI)
    later = datetime(2026, 11, 26, 21, 30, tzinfo=CHI)
    assert r.parse_when("at 9", later) == datetime(2026, 11, 27, 9, 0, tzinfo=CHI)


def test_weekly_and_weekday_repeats() -> None:
    thursday = datetime(2026, 11, 26, 9, 0, tzinfo=CHI)
    friday = thursday + timedelta(days=1)
    assert r.next_repeat(thursday, "weekly") == thursday + timedelta(days=7)
    assert r.next_repeat(thursday, "weekdays") == friday
    assert r.next_repeat(friday, "weekdays") == datetime(2026, 11, 30, 9, 0, tzinfo=CHI)
    saturday = thursday + timedelta(days=2)
    assert r.next_repeat(saturday, "weekdays") == datetime(2026, 11, 30, 9, 0, tzinfo=CHI)
    assert r.next_repeat(thursday, "") is None


def test_due_in_minutes_has_one_decimal(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    svc = ReminderService(db, bus, clock)
    row = svc.add("tea", clock.now() + timedelta(minutes=10, seconds=20))
    assert row["due_in_min"] == 10.3


def test_upcoming_includes_the_exact_cutoff_and_nothing_after(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    svc = ReminderService(db, bus, clock)
    svc.add("edge", clock.now() + timedelta(hours=24))
    svc.add("after", clock.now() + timedelta(hours=24, seconds=10))
    assert [x["text"] for x in svc.upcoming(24)] == ["edge"]


def test_cancel_reports_only_a_real_cancel(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    svc = ReminderService(db, bus, clock)
    row = svc.add("tea", "in 10 minutes")
    assert svc.cancel(9999) is False
    assert svc.cancel(row["id"]) is True
    assert svc.cancel(row["id"]) is False


def test_snooze_is_kept_between_one_minute_and_a_day(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    svc = ReminderService(db, bus, clock)
    row = svc.add("tea", "in 10 minutes")
    short = svc.snooze(row["id"], 0)
    assert short["due_at"] == (clock.now() + timedelta(minutes=1)).timestamp()
    long = svc.snooze(row["id"], 5000)
    assert long["due_at"] == (clock.now() + timedelta(minutes=24 * 60)).timestamp()


async def test_a_daily_reminder_missed_for_a_day_moves_past_now(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    svc = ReminderService(db, bus, clock)
    row = svc.add("water the plants", clock.now() + timedelta(minutes=30), repeat="daily")
    clock.freeze(NOW + timedelta(days=1, minutes=30))  # exactly the next day's time
    # 0.2.0: a day late is past MISSED_AFTER_S, so it is reported as missed instead of rung late (it was rung in 0.1.6)
    assert await svc.check_due() == []
    assert svc.get(row["id"])["due_at"] == (NOW + timedelta(days=2, minutes=30)).timestamp()
    assert await svc.check_due() == []  # not again at the same moment


async def test_the_scheduler_loop_fires_and_stops(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    got: list[dict[str, Any]] = []

    async def notify(payload: dict[str, Any]) -> None:
        got.append(payload)

    svc = ReminderService(db, bus, clock, notify=notify)
    svc.add("now", clock.now())
    svc.start()
    assert svc._task is not None
    for _ in range(50):
        if got:
            break
        await asyncio.sleep(0.01)
    await svc.stop()
    assert [g["text"] for g in got] == ["now"]
    assert svc._task is None


class Journal:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def record(self, kind: str, label: str, inverse: dict[str, Any], source: str = "") -> None:
        self.calls.append((kind, inverse))


async def test_timer_tool_defaults_and_label(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    svc = ReminderService(db, bus, clock)
    reg = ToolRegistry()
    register_reminder_tools(reg, svc)
    timer = reg.get("set_timer")
    assert timer is not None
    assert timer.input_schema["properties"]["minutes"]["minimum"] == 0
    ctx = ToolContext(source="voice", room="kitchen")
    only_seconds = await timer.handler({"seconds": 30}, ctx)
    assert only_seconds["due_at"] == clock.now().timestamp() + 30 and only_seconds["text"] == "Timer"
    assert only_seconds["room"] == "kitchen"  # the room it was asked in
    only_minutes = await timer.handler({"minutes": 2, "label": "pasta", "room": "den"}, ctx)
    assert only_minutes["due_at"] == clock.now().timestamp() + 120 and only_minutes["text"] == "pasta"
    assert only_minutes["room"] == "den"  # a room that was named wins


async def test_cancel_tool_records_an_undo_only_for_a_real_cancel(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    svc = ReminderService(db, bus, clock)
    reg = ToolRegistry()
    journal = Journal()
    register_reminder_tools(reg, svc, journal=journal)
    cancel = reg.get("cancel_reminder").handler  # type: ignore[union-attr]
    ctx = ToolContext(source="chat")
    row = svc.add("tea", "in 10 minutes")
    assert await cancel({"id": 9999}, ctx) == {"cancelled": False}
    assert await cancel({"id": row["id"]}, ctx) == {"cancelled": True}
    assert await cancel({"id": row["id"]}, ctx) == {"cancelled": False}
    assert journal.calls == [("reminder_restore", {"id": row["id"]})]
