"""Protein pacing: only the user's target, only a training day with a fully numbered food log and dinner left."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from basil.cos.kpis import KPIs
from basil.cos.protein import ProteinPace
from basil.integrations.health import HealthStore

CHI = ZoneInfo("America/Chicago")
NOW = datetime(2027, 3, 15, 16, 0, tzinfo=CHI)
DAY = "2027-03-15"


@pytest.fixture
def pace(db, clock):  # type: ignore[no-untyped-def]
    clock.freeze(NOW)
    HealthStore(db)
    return ProteinPace(db, clock, KPIs(db, clock)._training_days)


def eat(db, time: str, protein: float | None) -> None:  # type: ignore[no-untyped-def]
    HealthStore(db).add_food(DAY, f"meal {time}", time, 500, protein)


def train(db, source: str = "garmin") -> None:  # type: ignore[no-untyped-def]
    HealthStore(db).add_workout(DAY, "Strength Training", "06:15", 55, 128, 410, source)


async def test_the_target_is_only_owner_s(pace) -> None:  # type: ignore[no-untyped-def]
    assert await pace.instant("my protein target is 180 grams", person=False) is None
    assert "haven't given me a target" in (await pace.instant("how's my protein?", True))[0]
    assert "left it" in (await pace.instant("set my protein target to 900", True))[0] and pace.target() is None
    assert (await pace.instant("Set my protein goal to 180 g a day.", True))[0] == "Protein target set: 180 grams a day."
    assert pace.target() == 180
    assert (await pace.instant("how much protein do I have left today?", True))[0] == \
        "No food is logged today. Your target is 180 g."
    assert await pace.instant("log a protein shake", True) is None


async def test_the_line_needs_a_training_day_and_dinner_left(pace, db) -> None:  # type: ignore[no-untyped-def]
    await pace.instant("my protein target is 180", True)
    eat(db, "08:00", 50)
    eat(db, "12:30", 70)
    assert pace.heads_up(NOW) == []  # no session today
    train(db, "demo")
    assert pace.heads_up(NOW) == []  # the simulator's workout isn't his
    train(db)
    (line,) = pace.heads_up(NOW)
    assert line["text"] == "Training day: 60 g of protein short with dinner left (120 of your 180 g logged)"
    assert pace.heads_up(NOW.replace(hour=11)) == [] and pace.heads_up(NOW.replace(hour=21)) == []
    eat(db, "18:00", 10)
    assert pace.heads_up(NOW.replace(hour=19)) == []  # dinner is logged


async def test_a_half_known_day_says_nothing_unasked(pace, db) -> None:  # type: ignore[no-untyped-def]
    train(db)
    await pace.instant("my protein target is 150", True)
    assert pace.heads_up(NOW) == []  # nothing logged is not nothing eaten
    eat(db, "08:00", 140)
    assert pace.heads_up(NOW) == []  # under 20 g short
    eat(db, "12:00", None)
    await pace.instant("my protein target is 200", True)
    assert pace.heads_up(NOW) == []
    assert (await pace.instant("how is my protein", True))[0] == \
        "140 g of protein logged today, 60 g short of your 200. 1 item has no protein number."


def test_only_a_dinner_time_counts_as_dinner() -> None:
    from basil.cos.protein import _dinner

    assert all(_dinner(t) for t in ("18:30", "17:00", "6 PM", "7:15pm", "Dinner", "2026-12-03T19:00"))
    assert not any(_dinner(t) for t in ("08:00", "8:00 AM", "Breakfast", "12 PM", "", None))
