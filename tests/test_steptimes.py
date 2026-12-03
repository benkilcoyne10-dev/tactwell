"""Time estimates that learn: only Start then Done records; new estimates lean on those records."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from basil.clock import Clock
from basil.cos.smaller import Breakdown
from basil.cos.steptimes import StepTimes

CHI = ZoneInfo("America/Chicago")
NOON = datetime(2026, 12, 3, 12, 0, tzinfo=CHI)


def timer(db) -> tuple[StepTimes, Clock]:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(NOON)
    return StepTimes(db, clock), clock


def timed(times: StepTimes, clock: Clock, step: str, estimate: int, took: int) -> None:
    times.start(step, estimate)
    clock.freeze(clock.now() + timedelta(minutes=took))
    times.done()


def test_only_start_then_done_records(db) -> None:  # type: ignore[no-untyped-def]
    times, clock = timer(db)
    assert times.done() is None
    times.start("Open the email", 3)
    times.cancel()
    times.start("Print the form", 5)
    times.start("Sign it", 2)  # the first one is dropped
    clock.freeze(NOON + timedelta(minutes=4))
    assert times.running()["elapsed"] == 4  # type: ignore[index]
    assert times.done() == {"step": "Sign it", "estimate": 2, "actual": 4, "at": "2026-12-03T12:04-06:00"}
    times.start("Left running", 5)
    clock.freeze(NOON + timedelta(hours=6))
    assert times.running() is None and times.done() is None
    assert [r["step"] for r in times.history()] == ["Sign it"]
    with pytest.raises(ValueError):
        times.start("  ", 5)


def test_estimates_change_only_with_enough_clear_evidence(db) -> None:  # type: ignore[no-untyped-def]
    times, clock = timer(db)
    steps = [{"text": "Call the clerk", "minutes": 10}]
    timed(times, clock, "a", 10, 20)
    timed(times, clock, "b", 10, 15)
    assert times.adjust(steps) == steps  # two samples: The user's number stays
    timed(times, clock, "c", 4, 6)
    assert times.adjust(steps) == [{"text": "Call the clerk", "minutes": 15, "base": 10,
                                    "why": "your last 3 steps ran 1.5× the estimate"}]
    for took in (34, 35, 40):
        timed(times, clock, "Call the clerk.", 10, took)
    assert times.adjust(steps)[0]["why"] == "usually 35 min (3 times)"
    assert "took 40" in times.summary()
    assert times.answer("Basil, how good are my time estimates?") == times.summary()
    assert times.answer("how long is the drive") is None


def test_close_estimates_stay(db) -> None:  # type: ignore[no-untyped-def]
    times, clock = timer(db)
    for took in (10, 11, 9):
        timed(times, clock, f"s{took}", 10, took)
    steps = [{"text": "x", "minutes": 8}]
    assert times.adjust(steps) == steps
    assert "estimates stay" in times.summary()


async def test_a_saved_split_shows_learned_minutes_without_saving_them(db) -> None:  # type: ignore[no-untyped-def]
    times, clock = timer(db)
    for name in "abc":
        timed(times, clock, name, 5, 10)
    split = Breakdown(db, None)
    split.times = times
    saved = '{"title": "T", "steps": [{"text": "Open it", "minutes": 3}], "total_min": 3}'
    db.set_setting(split._key("T"), saved)
    out = await split.split("T")
    assert out["steps"][0]["minutes"] == 6 and out["total_min"] == 6 and out["cached"]
    assert db.get_setting(split._key("T"), "") == saved
