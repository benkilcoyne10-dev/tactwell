"""Bedtime target from data: his own usual night, his own calendar, only on a low-battery night before a
heavy, early day. Mocked health rows and calendar; no Garmin or Google."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from basil.cos.bedtime import bedtime_target, plan_tomorrow, register_bedtime_tools, usual_sleep
from basil.integrations.health import HealthStore
from basil.skills.registry import ToolContext, ToolRegistry

CHI = ZoneInfo("America/Chicago")
NOW = datetime(2026, 12, 3, 20, 30, tzinfo=CHI)
TOMORROW = "2026-12-04"


def nights(db, hours=(7.0, 7.5, 7.25, 6.75, 7.5, 7.0, 7.25, 7.5), battery=28.0, source="garmin"):  # type: ignore[no-untyped-def]
    store = HealthStore(db)
    for i, h in enumerate(hours):
        day = (NOW.date() - timedelta(days=i)).isoformat()
        store.upsert_daily(day, source=source, sleep_hours=h, body_battery=battery if i == 0 else 60)
    return store


def ev(title, hh, mm=0, dur=60, day=TOMORROW, all_day=False):  # type: ignore[no-untyped-def]
    start = datetime.fromisoformat(f"{day}T{hh:02d}:{mm:02d}:00").replace(tzinfo=CHI)
    return {"title": title, "start": start.isoformat(), "end": (start + timedelta(minutes=dur)).isoformat(),
            "all_day": all_day}


HEAVY = [ev("Coaching: Mike", 7), ev("Clerk call", 9), ev("ENGL 1110 block", 11, dur=120), ev("Lift", 16)]


def test_usual_sleep_is_his_median_and_needs_a_week(db) -> None:  # type: ignore[no-untyped-def]
    nights(db)
    assert usual_sleep(db, NOW.date()) == (7.25, 8)
    assert usual_sleep(db, NOW.date() - timedelta(days=5))[0] is None  # only three nights by then


def test_demo_rows_never_count(db) -> None:  # type: ignore[no-untyped-def]
    nights(db, source="demo")
    assert usual_sleep(db, NOW.date()) == (None, 0)
    assert bedtime_target(db, HEAVY, NOW) is None


def test_low_battery_and_an_early_heavy_day_gives_one_line(db) -> None:  # type: ignore[no-untyped-def]
    nights(db)
    out = bedtime_target(db, HEAVY, NOW)
    assert out is not None
    # wake 5:45 (7:00 minus 75 min), minus 7 h 15 m, minus 15 min to fall asleep = 10:15 PM
    assert out["bed"] == "2026-12-03T22:15-06:00" and out["usual_sleep_h"] == 7.25
    assert out["text"] == ("Body battery's at 28 and tomorrow starts with Coaching: Mike at 7 AM (4 things on the "
                           "calendar). Lights out by 10:15 PM gets you your usual 7 h 15 m.")


def test_a_morning_flight_wakes_him_for_the_airport(db) -> None:  # type: ignore[no-untyped-def]
    nights(db)
    out = bedtime_target(db, [ev("Flight to Chicago (AA 4482)", 8, 30, dur=90)], NOW)
    assert out is not None and "a flight" in out["text"]
    assert out["wake"] == "2026-12-04T05:45-06:00"  # 2 h early plus the drive


@pytest.mark.parametrize("battery,events", [
    (65.0, HEAVY),                                                   # battery fine
    (28.0, [ev("Coaching", 7), ev("Lunch", 12)]),                    # light day
    (28.0, [ev("A", 13), ev("B", 14), ev("C", 15), ev("D", 16)]),    # heavy but late start: not his wake time
    (28.0, [ev("Holiday", 0, all_day=True)]),
    (28.0, []),
])
def test_quiet_when_it_does_not_matter(db, battery, events) -> None:  # type: ignore[no-untyped-def]
    nights(db, battery=battery)
    assert bedtime_target(db, events, NOW) is None


def test_past_the_bedtime_it_says_what_is_left_not_a_lecture(db) -> None:  # type: ignore[no-untyped-def]
    nights(db)
    late = NOW.replace(hour=23, minute=30)
    out = bedtime_target(db, HEAVY, late)
    assert out is not None and "meant lights out by 10:15 PM" in out["text"]
    assert "about 6 h" in out["text"]


def test_five_booked_hours_is_heavy_too():
    plan = plan_tomorrow([ev("Workshop", 8, dur=300)], datetime.fromisoformat(TOMORROW).date(), CHI)
    assert plan is not None and plan["booked_h"] == 5.0


async def test_evening_rundown_carries_it(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.headsup import HeadsUp

    nights(db)

    class Google:
        name = "google"

        async def events(self, start, end):  # type: ignore[no-untyped-def]
            return HEAVY

    clock.freeze(NOW)
    h = HeadsUp(clock, db, google=Google(), health=HealthStore(db))
    text = await h.evening()
    assert "Lights out by 10:15 PM" in text


async def test_tool_answers_even_with_a_full_battery(db, clock) -> None:  # type: ignore[no-untyped-def]
    nights(db, battery=80.0)

    class Google:
        name = "google"

        async def events(self, start, end):  # type: ignore[no-untyped-def]
            return HEAVY

    clock.freeze(NOW)
    registry = ToolRegistry()
    register_bedtime_tools(registry, db, clock, Google())
    out = (await registry.execute("bedtime_target", {}, ToolContext(session="zz-test", source="chat"))).data
    assert out["bed"] == "2026-12-03T22:15-06:00" and out["text"].startswith("Tomorrow starts with")


async def test_tool_is_honest_without_history(db, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(NOW)
    registry = ToolRegistry()
    register_bedtime_tools(registry, db, clock, None)
    out = (await registry.execute("bedtime_target", {}, ToolContext(session="zz-test", source="chat"))).data
    assert "Not enough real nights" in out["note"]


def test_after_midnight_the_coming_morning_is_today() -> None:
    from datetime import date, datetime

    from basil.cos.bedtime import next_day

    assert next_day(datetime(2026, 12, 1, 0, 30)) == date(2026, 12, 1)
    assert next_day(datetime(2026, 12, 1, 22, 0)) == date(2026, 12, 2)
