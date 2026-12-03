"""Backwards morning plan: only his own step lengths and drive times, only for an early first event."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from basil.clock import Clock
from basil.cos.leaveby import LeaveBy
from basil.cos.morningplan import MorningPlan, build, parse_step

CHICAGO = ZoneInfo("America/Chicago")
DAY = date(2026, 12, 4)
PRACTICE = {"id": "p", "title": "Practice", "location": "Northside High, Springfield", "start": "2026-12-04T07:30:00-06:00"}


class Cal:
    name = "google"

    def __init__(self, *events: dict[str, Any]) -> None:
        self.list = list(events)

    async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
        return [e for e in self.list if e["start"].startswith(start.date().isoformat())]


def test_teaching_a_step() -> None:
    assert parse_step("Basil, my shower takes 15 minutes") == ("shower", 15)
    assert parse_step("coffee takes me about 10 min") == ("coffee", 10)
    assert parse_step("I need 20 minutes to get ready") == ("getting ready", 20)
    assert parse_step("it takes me 45 minutes to work out") == ("workout", 45)
    assert parse_step("breakfast is 15 minutes") == ("breakfast", 15)
    assert parse_step("my run is 30 minutes") is None  # a report, not how long his morning takes
    assert parse_step("the report takes 20 minutes") is None
    assert parse_step("shower takes 500 minutes") is None
    assert parse_step("Northside High is 12 minutes away") is None


def test_the_timeline_counts_back_from_the_drive(db) -> None:  # type: ignore[no-untyped-def]
    lb = LeaveBy(db, Clock("America/Chicago"))
    lb.teach("Northside High", 12)
    plan = build([PRACTICE], DAY, CHICAGO, {"coffee": 10, "shower": 15}, lb)
    assert plan is not None
    assert [(r["at"], r["label"]) for r in plan["rows"]] == [
        ("6:53 AM", "Shower · 15 min"), ("7:08 AM", "Coffee · 10 min"),
        ("7:18 AM", "Leave for Northside High · 12 min drive"), ("7:30 AM", "Practice")]
    assert plan["wake"] == "6:53 AM"
    assert plan["text"] == ("Up at 6:53 AM for Practice at 7:30 AM: shower 15, coffee 10 minutes, then leave for "
                            "Northside High at 7:18 AM.")


def test_snow_adds_ten_and_a_flight_uses_the_airport_lead(db) -> None:  # type: ignore[no-untyped-def]
    lb = LeaveBy(db, Clock("America/Chicago"))
    lb.teach("Northside High", 12)
    icy = {"hours": [{"time": "2026-12-04T07:00", "label": "Light snow"}]}
    plan = build([PRACTICE], DAY, CHICAGO, {"shower": 15}, lb, icy)
    assert plan and plan["rows"][-2]["at"] == "7:08 AM" and "10 more for snow" in plan["rows"][-2]["label"]
    flight = {"title": "Flight AA 4482", "start": "2026-12-04T08:30:00-06:00"}
    plan = build([flight], DAY, CHICAGO, {"shower": 15}, lb)
    assert plan and plan["wake"] == "5:30 AM" and plan["rows"][-2]["at"] == "5:45 AM"


def test_no_plan_without_steps_or_an_early_start_and_an_unknown_drive_is_said(db) -> None:  # type: ignore[no-untyped-def]
    assert build([PRACTICE], DAY, CHICAGO, {}) is None
    late = {"title": "Lunch", "start": "2026-12-04T12:00:00-06:00"}
    assert build([late], DAY, CHICAGO, {"shower": 15}) is None
    all_day = {"title": "Holiday", "start": "2026-12-04", "all_day": True}
    assert build([all_day], DAY, CHICAGO, {"shower": 15}) is None
    plan = build([PRACTICE], DAY, CHICAGO, {"shower": 15})
    assert plan and [r["label"] for r in plan["rows"]] == [
        "Shower · 15 min", "Practice", "No drive time saved for Northside High, so none is counted."]


async def test_the_card_shows_the_night_before_and_that_morning_only(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    plans = MorningPlan(db, clock, Cal(PRACTICE))
    clock.freeze(datetime(2026, 12, 3, 20, 0, tzinfo=CHICAGO))
    assert await plans.card() is None  # no step taught: no guess
    plans.set_step("shower", 15)
    assert (await plans.card() or {})["wake"] == "7:15 AM"
    for hour, minute, shown in ((14, 0, False), (6, 0, True), (7, 45, False)):
        day = 3 if hour == 14 else 4
        clock.freeze(datetime(2026, 12, day, hour, minute, tzinfo=CHICAGO))
        assert bool(await plans.card()) is shown, (hour, minute)


async def test_asking_teaching_and_dropping(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 3, 14, 0, tzinfo=CHICAGO))
    plans = MorningPlan(db, clock, Cal(PRACTICE))
    assert "my shower takes 15 minutes" in (await plans.answer("when do I need to wake up?") or "")
    assert (await plans.answer("my shower takes 15 minutes") or "").startswith("Got it: shower takes 15")
    assert (await plans.answer("Basil, what time should I get up tomorrow?") or "").startswith("Up at 7:15 AM")
    assert await plans.answer("forget Northside High") is None
    assert await plans.answer("forget coffee") is None  # never saved: not ours to claim
    assert await plans.answer("take shower off my morning plan") == "Dropped shower from your morning plan."
    assert plans.steps() == {}
    with pytest.raises(ValueError):
        plans.set_step("nap", 10)


async def test_sample_calendar_is_never_planned(db) -> None:  # type: ignore[no-untyped-def]
    sample = Cal(PRACTICE)
    sample.name = "fixture"
    plans = MorningPlan(db, Clock("America/Chicago"), sample)
    plans.set_step("shower", 15)
    assert await plans.plan(DAY) is None
    assert plans.for_events([PRACTICE], DAY) is None


async def test_the_evening_look_ahead_says_the_plan(db) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.headsup import HeadsUp

    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 3, 20, 30, tzinfo=CHICAGO))
    headsup = HeadsUp(clock, db, None, Cal(PRACTICE), None, None)
    headsup.morningplan = MorningPlan(db, clock, headsup.google)
    assert "Up at" not in await headsup.evening()
    headsup.morningplan.set_step("shower", 15)
    assert "Up at 7:15 AM for Practice at 7:30 AM: shower 15 minutes." in await headsup.evening()


async def test_the_whole_app_answers_without_a_model_call(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        taught = await basil.chat("Basil, my shower takes 15 minutes", session="zz-test")
        assert taught["text"].startswith("Got it: shower takes 15")
        assert basil.leaveby.places() == {}  # "shower is ..." never lands as a drive place
        asked = await basil.chat("When do I need to wake up?", session="zz-test")
        assert any(s in asked["text"] for s in ("shower", "before 11 AM", "couldn't read your calendar"))
        assert not basil.brain._client.stream_calls
    finally:
        await basil.stop()


def test_bedtime_uses_the_plans_wake(db) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.bedtime import bedtime_target
    from tests.test_bedtime import HEAVY, NOW, nights

    nights(db)
    wake = datetime.fromisoformat(HEAVY[0]["start"]).replace(hour=5, minute=0)
    out = bedtime_target(db, HEAVY, NOW, force=True, wake=wake)
    assert out and out["wake"] == wake.isoformat(timespec="minutes")


def test_a_capital_f_flight_still_uses_the_airport_lead(db) -> None:  # type: ignore[no-untyped-def]
    plan = build([{"title": "Flight to Denver", "start": "2026-12-04T07:00:00-06:00"}], DAY, CHICAGO, {"shower": 15})
    assert plan is not None and "airport" in plan["text"]


@pytest.mark.parametrize("title", ["CS 101 lecture", "PT 0600", "MATH 2410"])
def test_a_course_code_is_not_a_flight(title: str) -> None:
    plan = build([{"title": title, "start": "2026-12-04T07:00:00-06:00"}], DAY, CHICAGO, {"shower": 15})
    assert plan is not None and "airport" not in plan["text"]


def test_how_long_a_step_takes_is_never_saved_as_a_drive() -> None:
    from basil.cos.leaveby import parse_teach

    for said in ("my run is 30 minutes", "stretching is 10 minutes", "my lift is 20 minutes"):
        assert parse_teach(said) is None
    assert parse_teach("my run is 20 minutes away") == ("run", 20)


async def test_a_calendar_that_fails_is_not_a_free_morning(db) -> None:  # type: ignore[no-untyped-def]
    class Down:
        name = "google"

        async def events(self, start: Any, end: Any) -> list[Any]:
            raise OSError("offline")

    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 3, 20, 0, tzinfo=CHICAGO))
    morning = MorningPlan(db, clock, Down())
    await morning.answer("my shower takes 15 minutes")
    said = await morning.answer("when do I need to wake up?")
    assert said and "couldn't read your calendar" in str(said)
