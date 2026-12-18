"""'When did I last work out?' is answered in code from real records."""
from datetime import datetime
from typing import Any

from basil.clock import Clock
from basil.integrations.fitlog import WorkoutLog
from basil.integrations.health import HealthStore
from basil.cos.lifts import LiftLog
from tests.conftest import CHICAGO


async def test_the_last_real_workout_and_never_a_sample(db: Any) -> None:
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 14, 9, 0, tzinfo=CHICAGO))
    health = HealthStore(db)
    log = WorkoutLog(db, clock, LiftLog(db, clock), health)
    health.add_workout("2026-12-13", "Running", "07:00", 30, source="demo")
    ask = "when did I last work out?"
    assert await log.instant(ask, True) == ("I have no workout logged or recorded yet.", "last_workout")
    health.add_workout("2026-12-10", "Running", "07:00", 30, source="garmin")
    assert (await log.instant(ask, True))[0] == "Your last workout was Thursday, December 10, 4 days ago."

    async def yes() -> bool:
        return True

    log.private = yes
    assert (await log.instant("when was my last workout", True))[0].endswith("4 days ago: Running 30 min.")
    assert await log.instant(ask, False) is None
    assert await log.instant("when did I last go to Target", True) is None


async def test_the_week_count_and_the_lift_asks(db: Any) -> None:
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 8, 9, 0, tzinfo=CHICAGO))
    lifts = LiftLog(db, clock)
    log = WorkoutLog(db, clock, lifts, HealthStore(db))
    assert (await log.instant("what's my bench max", True))[0] == "I have no bench sets logged yet."
    assert await log.instant("what did I do last time on tuesday", True) is None
    lifts.add("bench press", 3, 205)
    clock.freeze(datetime(2026, 12, 14, 9, 0, tzinfo=CHICAGO))
    lifts.add("bench", 5, 185)
    said = lambda t: log.instant(t, True)  # noqa: E731
    assert (await said("what did I lift last time on bench?"))[0] == "Last bench: 185 for 5, December 14."
    assert (await said("what's my bench max"))[0] == "Your heaviest logged bench set: 205 for 3, December 8."
    assert (await said("how many times did I work out this week"))[0] == "1 workout day logged or recorded since Monday."
