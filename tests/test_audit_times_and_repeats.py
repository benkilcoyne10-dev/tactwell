"""Second audit pass, Nov 30: evening reminder times, and "already said" lists that trim the oldest entries."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from basil.clock import Clock
from basil.cos.checkins import CheckinService
from basil.cos.leaveby import SAID_KEY, LeaveBy
from basil.tools.reminders import ReminderService, parse_when
from tests.conftest import CHICAGO
from tests.test_leave_by import Cal, Weather


def test_an_evening_time_without_am_or_pm() -> None:
    evening = datetime(2026, 11, 30, 18, 0, tzinfo=CHICAGO)
    morning = datetime(2026, 11, 30, 6, 0, tzinfo=CHICAGO)
    for now in (evening, morning):
        assert parse_when("tonight at 9", now) == now.replace(hour=21)
        assert parse_when("tonight at 9:30", now) == now.replace(hour=21, minute=30)
    assert parse_when("at 7", evening) == evening.replace(hour=19)  # the next 7 o'clock, not tomorrow morning
    assert parse_when("today at 8", evening) == evening.replace(hour=20)
    assert parse_when("at 7", morning) == morning.replace(hour=7)
    assert parse_when("at 5", evening) == evening.replace(hour=5) + timedelta(days=1)  # both passed: tomorrow 5 AM
    assert parse_when("tomorrow at 9", evening) == evening.replace(hour=9) + timedelta(days=1)
    assert parse_when("09:00", evening) == evening.replace(hour=9) + timedelta(days=1)  # a leading zero is a 24-h time
    assert parse_when("at 7 am", evening) == evening.replace(hour=7) + timedelta(days=1)
    assert parse_when("tonight at 11 pm", morning) == morning.replace(hour=23)


def test_checkins_forget_the_oldest_not_the_newest(db, clock) -> None:  # type: ignore[no-untyped-def]
    svc = CheckinService(db, None, clock, None, None, None)  # type: ignore[arg-type]
    old = [f"k{i:03d}" for i in range(500)]
    db.set_setting("checkins.seen", json.dumps(old))
    svc._mark(["new-1", "k100"])
    kept = json.loads(db.get_setting("checkins.seen"))
    assert len(kept) == 500 and kept[-2:] == ["new-1", "k100"] and "k000" not in kept  # k100 moved, so one goes
    assert kept[0] == "k001" and svc._seen() >= {"new-1", "k100"}


async def test_leave_by_is_said_once_even_with_a_long_history(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 4, 16, 38, tzinfo=CHICAGO))  # 4:48, less ten for the freezing forecast
    said: list[str] = []

    async def say(text: str) -> None:
        said.append(text)

    db.set_setting(SAID_KEY, json.dumps([f"zz{i:02d}:202611010900" for i in range(50)]))  # sorts after "g1:..."
    lb = LeaveBy(db, clock, Cal(), Weather("Clear"), say=say, home=lambda: True, quiet=lambda: False)
    lb.teach("Northside High", 12)
    await lb.tick()
    clock.freeze(clock.now() + timedelta(minutes=1))
    await lb.tick()
    assert len(said) == 1
    kept = json.loads(db.get_setting(SAID_KEY))
    assert len(kept) == 50 and kept[-1].startswith("g1:") and "zz00:202611010900" not in kept


def test_a_bare_small_hour_after_a_named_day_is_the_afternoon() -> None:
    friday = datetime(2026, 12, 4, 10, 0, tzinfo=CHICAGO)
    assert parse_when("tomorrow at 3", friday) == friday.replace(day=5, hour=15)
    assert parse_when("monday at 1:30", friday) == friday.replace(day=7, hour=13, minute=30)
    assert parse_when("tomorrow at 03:00", friday) == friday.replace(day=5, hour=3)  # a leading zero stays AM
    assert parse_when("tomorrow at 3 am", friday) == friday.replace(day=5, hour=3)
    assert parse_when("tomorrow at 7", friday) == friday.replace(day=5, hour=7)


def test_weekday_reminders_never_start_on_a_weekend(db, clock) -> None:  # type: ignore[no-untyped-def]
    reminders = ReminderService(db, None, clock)  # type: ignore[arg-type]
    saturday = datetime(2027, 1, 2, 9, 0, tzinfo=CHICAGO)
    assert reminders.add("stretch", saturday, repeat="weekdays")["due"].startswith("2027-01-04T09:00")
    assert reminders.add("stretch", saturday, repeat="daily")["due"].startswith("2027-01-02T09:00")
