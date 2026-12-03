from __future__ import annotations

from datetime import date, timedelta

import pytest

from basil.cos.habits import Habits

TODAY = date(2026, 11, 26)  # a Thursday


def days(*offsets: int) -> set[str]:
    return {(TODAY - timedelta(days=o)).isoformat() for o in offsets}


def test_streak_forgives_one_miss_per_week() -> None:
    assert Habits.streak(days(0, 1, 2), TODAY) == 3
    assert Habits.streak(days(1, 2), TODAY) == 2  # today not done yet doesn't break it
    assert Habits.streak(days(0, 2, 3), TODAY) == 3  # one miss this week (Tue) is forgiven
    assert Habits.streak(days(0, 2, 4), TODAY) == 2  # a second miss in the same week ends it
    assert Habits.streak(set(), TODAY) == 0
    assert Habits.streak(days(2, 3), TODAY) == 2  # yesterday is the free miss while today is still open
    assert Habits.streak(days(2, 4), TODAY) == 1  # a second miss in that week still ends it
    assert Habits.streak(days(3, 4), TODAY) == 0  # two days missed in a row this week


async def test_a_private_habit_carries_its_weekly_trend(db, bus) -> None:  # type: ignore[no-untyped-def]
    assert Habits.weekly(set(), TODAY) == []
    # TODAY is a Thursday: offsets 4-10 are last week, 11-17 the week before; 0 is this week (not finished)
    assert Habits.weekly(days(0, 4, 5, 12), TODAY) == [{"week": "2026-11-09", "days": 1},
                                                       {"week": "2026-11-16", "days": 2}]
    h = Habits(db, bus, today_fn=lambda: TODAY)
    await h.add("Quiet one", private=True)
    await h.set("quiet_one", "2026-11-18")
    assert h.stats("quiet_one")["weekly"] == [{"week": "2026-11-16", "days": 1}]
    assert "weekly" not in h.stats("train")
    assert all(row["key"] != "quiet_one" for row in h.snapshot(include_private=False)["habits"])


async def test_the_heatmap_snapshot_reaches_a_year_back(db, bus) -> None:  # type: ignore[no-untyped-def]
    h = Habits(db, bus, today_fn=lambda: TODAY)
    await h.set("meditate", "2025-12-01")
    row = h.snapshot(weeks=53)["habits"][0]
    assert row["grid_start"] == "2025-11-24" and "2025-12-01" in row["days"]


def test_watch_workouts_count_as_training(db, bus) -> None:
    from basil.integrations.health import HealthStore

    store = HealthStore(db)
    store.add_workout("2026-11-25", "Strength Training", "15:00", 46, 134, None, "garmin")
    store.add_workout("2026-11-24", "Running", "07:00", 20, 160, None, "demo")
    h = Habits(db, bus, today_fn=lambda: TODAY)
    train = h.stats("train")
    assert "2026-11-25" in train["days"] and "2026-11-24" not in train["days"] and train["streak"] == 1


async def test_log_toggle_find_and_private(db, bus, recorder) -> None:
    h = Habits(db, bus, today_fn=lambda: TODAY)
    assert [x["key"] for x in h.list()] == ["meditate", "train", "food_log"]
    out = await h.set("i meditated", None)
    assert out["key"] == "meditate" and out["done_today"] and out["streak"] == 1
    await h.set("meditate", (TODAY - timedelta(days=1)).isoformat())
    assert h.stats("meditate")["streak"] == 2 and h.stats("meditate")["last30"] == 2
    await h.set("meditate", done=False)
    assert not h.stats("meditate")["done_today"]
    with pytest.raises(ValueError):
        await h.set("train", (TODAY + timedelta(days=1)).isoformat())
    with pytest.raises(KeyError):
        await h.set("juggling")
    await h.add("No-spend day", private=True)
    assert "no_spend_day" not in [x["key"] for x in h.list(include_private=False)]
    snap = h.snapshot(weeks=4)
    assert snap["habits"][0]["grid_start"] == "2026-11-02"  # Monday four weeks back
    assert recorder.of("habits.changed")
