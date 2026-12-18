"""Health patterns (basil/insights/patterns.py): one row per day from Garmin, training, habits and the calendar,
then grouped means with honesty gates. Synthetic data only."""
from __future__ import annotations

import asyncio
import random
from datetime import date, datetime, timedelta, timezone

from basil.cos.habits import SCHEMA as HABITS
from basil.insights import patterns as P
from basil.integrations.garmin_strength import SCHEMA as STRENGTH

TODAY = date(2026, 6, 1)
TZ = timezone(timedelta(hours=-6))


def _seed(db, days: int = 60, busy_stress: float = 8.0, gym_hrv: float = 0.0, seed: int = 7):  # type: ignore[no-untyped-def]
    """Every third day is a busy calendar day (stress + busy_stress); every other day a workout day."""
    db.conn.executescript(HABITS + STRENGTH)
    rng = random.Random(seed)
    events = []
    for i in range(days, 0, -1):
        d = TODAY - timedelta(days=i)
        busy = i % 3 == 0
        gym = i % 2 == 0
        db.execute("INSERT INTO health_daily(date, sleep_hours, sleep_score, resting_hr, hrv, steps, body_battery, "
                   "stress, source) VALUES(?,?,?,?,?,?,?,?, 'garmin')",
                   (d.isoformat(), 7 + rng.gauss(0, .3), 80 + rng.gauss(0, 3), 55, 50 + rng.gauss(0, 3), 8000,
                    70 + rng.gauss(0, 4), 25 + rng.gauss(0, 3) + (busy_stress if busy else 0)))
        if (i + 1) % 2 == 0 and gym_hrv:  # this row's night follows a gym day: its HRV moves by gym_hrv
            db.execute("UPDATE health_daily SET hrv=hrv+? WHERE date=?", (gym_hrv, d.isoformat()))
        if gym:
            db.execute("INSERT INTO workouts(date, start, kind, duration_min, source) VALUES(?, '07:00', "
                       "'Strength Training', 50, 'garmin')", (d.isoformat(),))
        if busy:
            for h in (8, 9, 10, 13, 14):  # five back-to-back-ish hours from 8 AM
                start = datetime(d.year, d.month, d.day, h, 0, tzinfo=TZ)
                events.append({"start": start.isoformat(), "end": (start + timedelta(minutes=55)).isoformat(),
                               "all_day": False})
        else:
            start = datetime(d.year, d.month, d.day, 11, 0, tzinfo=TZ)
            events.append({"start": start.isoformat(), "end": (start + timedelta(hours=1)).isoformat(),
                           "all_day": False})
    return events


def test_calendar_features_merge_overlaps_and_count_back_to_back() -> None:
    def ev(h1: float, h2: float, **kw):  # type: ignore[no-untyped-def]
        base = datetime(2026, 5, 4, tzinfo=TZ)
        return {"start": (base + timedelta(hours=h1)).isoformat(), "end": (base + timedelta(hours=h2)).isoformat(), **kw}

    out = P.calendar_features([ev(9, 10), ev(9.5, 11), ev(11.1, 12), ev(15, 16), ev(0, 24, all_day=True)], TZ)
    day = out["2026-05-04"]
    assert day["events"] == 4                 # the all-day marker isn't time spent
    assert day["busy_hours"] == 3.9           # 9-11 merged, 11:06-12, 15-16
    assert day["first_start"] == 9 and day["last_end"] == 16
    assert day["back_to_back"] == 1           # 11:00 -> 11:06 (the overlap isn't a gap)


def test_build_days_has_one_row_per_day_with_every_column(db) -> None:  # type: ignore[no-untyped-def]
    events = _seed(db, days=30)
    db.execute("INSERT INTO habits(key, name, created_at) VALUES('walk', 'Walk', ?)",
               (datetime(2026, 5, 20).timestamp(),))
    db.execute("INSERT INTO habit_log(key, day, created_at) VALUES('walk', '2026-05-25', 0)")
    db.execute("INSERT INTO health_daily(date, stress, steps, source) VALUES('2026-05-31', 99, 9000, 'demo')"
               " ON CONFLICT(date) DO UPDATE SET source='demo'")
    rows = P.build_days(db, TODAY, 90, events, TZ)
    assert len(rows) == 29 and rows[0]["date"] == "2026-05-02"   # the demo day never counts
    by = {r["date"]: r for r in rows}
    gym = by["2026-05-30"]                                       # i == 2: a workout day, not busy
    assert gym["workout"] and gym["workout_kind"] == "Strength Training" and gym["workout_min"] == 50
    assert by["2026-05-29"]["calendar"]["busy_hours"] == 4.58 and by["2026-05-29"]["calendar"]["events"] == 5
    assert by["2026-05-29"]["calendar"]["first_start"] == 8
    assert by["2026-05-25"]["habits"] == {"walk": True}
    assert "walk" not in by["2026-05-10"]["habits"]              # before the habit existed: unknown, not "no"
    assert by["2026-05-09"]["weekend"] and not by["2026-05-11"]["weekend"]
    assert all(r["calendar"] is None for r in P.build_days(db, TODAY, 90, None))


def test_watch_off_days_and_today_drop_their_stress(db) -> None:  # type: ignore[no-untyped-def]
    # no habits or strength tables here (a new install): the rows still build
    db.execute("INSERT INTO health_daily(date, stress, steps, body_battery, source) VALUES "
               "('2026-05-30', 30, 400, 60, 'garmin'), ('2026-06-01', 30, 9000, 60, 'garmin')")
    rows = {r["date"]: r for r in P.build_days(db, TODAY)}
    assert rows["2026-05-30"]["stress"] is None and rows["2026-05-30"]["body_battery"] is None
    assert rows["2026-06-01"]["stress"] is None and rows["2026-06-01"]["body_battery"] == 60


def test_a_real_gap_passes_the_gates_and_is_said_as_a_pattern(db) -> None:  # type: ignore[no-untyped-def]
    events = _seed(db, days=60, busy_stress=8.0)
    rows = P.build_days(db, TODAY, 90, events, TZ)
    out = P.answer(rows, P.BASE_FACTORS, "stress")
    assert out["findings"], out
    first = out["findings"][0]
    assert first.startswith("On days with") and "your stress ran" in first and "higher" in first
    assert "days with," in first and "without" in first           # n on each side
    assert "not proof of cause" in out["say"]
    for word in ("bad", "poor", "stale", "neglect", "failing", "cause stress", "causes"):
        assert word not in out["say"].lower()
    # what goes with lower stress shows up for "helps", not "stress"
    helps = P.answer(rows, P.BASE_FACTORS, "helps")
    assert all("higher" not in f or "stress" not in f for f in helps["findings"])


def test_no_real_difference_reports_nothing(db) -> None:  # type: ignore[no-untyped-def]
    events = _seed(db, days=60, busy_stress=0.0)
    out = P.answer(P.build_days(db, TODAY, 90, events, TZ), P.BASE_FACTORS, "all")
    assert out["findings"] == [] and out["say"].startswith("Nothing clear yet across")


def test_too_few_days_on_one_side_says_how_many_more(db) -> None:  # type: ignore[no-untyped-def]
    _seed(db, days=40, busy_stress=8.0)
    db.execute("INSERT INTO habits(key, name, created_at) VALUES('read', 'Read', 0)")
    for i in range(1, 5):  # four logged days, a big stress gap on them: still not enough to say
        day = (TODAY - timedelta(days=i * 5)).isoformat()
        db.execute("INSERT INTO habit_log(key, day, created_at) VALUES('read', ?, 0)", (day,))
        db.execute("UPDATE health_daily SET stress=stress-15 WHERE date=?", (day,))
    result = P.patterns(P.build_days(db, TODAY), P.habit_factors(db))
    assert result["found"] == []
    assert result["waiting"][0]["need"] == 6 and result["waiting"][0]["say"] == 'Days you logged "Read": 6 more days needed.'


def test_under_twenty_days_waits_for_data(db) -> None:  # type: ignore[no-untyped-def]
    _seed(db, days=12)
    out = P.answer(P.build_days(db, TODAY), P.BASE_FACTORS)
    assert out["findings"] == [] and "8 more days" in out["say"]


def test_compare_gates() -> None:
    hrv = next(o for o in P.OUTCOMES if o.key == "hrv")
    big = P.compare([60.0, 62, 58, 61, 59, 63, 60, 57, 62, 61], [50.0, 52, 48, 51, 49, 53, 50, 47, 52, 51])
    assert big["n_with"] == big["n_without"] == 10 and round(big["diff"]) == 10 and big["d"] > 3 and P.passes(big, hrv)
    nine = P.compare([60.0, 62, 58, 61, 59, 63, 60, 57, 62], [50.0, 52, 48, 51, 49, 53, 50, 47, 52, 51])
    assert not P.passes(nine, hrv)                                # under 10 on a side
    tiny = P.compare([50.5, 51.5] * 6, [50.0, 51.0] * 6)
    assert not P.passes(tiny, hrv)                                # a half-point gap isn't worth naming
    noisy = P.compare([40.0, 70, 45, 65, 50, 75, 42, 68, 48, 72], [38.0, 66, 44, 62, 47, 70, 40, 65, 45, 69])
    assert not P.passes(noisy, hrv)                               # 3 ms inside 13 ms of day-to-day swing


def test_next_day_outcomes_read_the_following_row(db) -> None:  # type: ignore[no-untyped-def]
    events = _seed(db, days=60, busy_stress=0.0, gym_hrv=8.0)
    found = P.patterns(P.build_days(db, TODAY, 90, events, TZ), P.BASE_FACTORS)["found"]
    gym_hrv = [f for f in found if f["factor"] == "workout" and f["outcome"] == "hrv"]
    assert gym_hrv and gym_hrv[0]["diff"] > 6 and not gym_hrv[0]["worse"]
    assert gym_hrv[0]["say"].startswith("On workout days, your HRV that night ran")


def test_tool_skips_the_fixture_calendar(db) -> None:  # type: ignore[no-untyped-def]
    from basil.skills.registry import ToolRegistry

    _seed(db, days=30)

    class Clock:
        def now(self) -> datetime:
            return datetime(2026, 6, 1, 9, tzinfo=TZ)

    class Fixture:
        name = "fixture"

        async def events(self, start, end):  # type: ignore[no-untyped-def]
            raise AssertionError("the fixture calendar is sample data")

    registry = ToolRegistry()
    P.register_pattern_tools(registry, db, Fixture(), Clock())
    tool = registry.get("health_patterns")
    assert tool is not None and tool.category == "health"
    out = asyncio.run(tool.handler({"focus": "stress"}, None))
    assert out["calendar"] is False and "calendar wasn't readable" in out["say"] and out["days"] == 30


def test_weekly_line_once_a_week_and_never_the_same_twice(db) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.judgment import one

    _seed(db, days=60, busy_stress=0.0, gym_hrv=8.0)

    class Clock:
        day = datetime(2026, 6, 1, 7, tzinfo=TZ)

        def now(self) -> datetime:
            return self.day

    clock = Clock()
    weekly = P.WeeklyPattern(db, None, clock)
    found = asyncio.run(weekly.next())
    assert found and found["key"] == "workout:hrv"
    assert found["brief"].startswith("On workout days, your HRV that night ran") and "(" not in found["brief"]
    assert one(found["brief"])                                   # the morning judgment's word rules let it through
    assert asyncio.run(weekly.next()) is not None                # not said yet: it's still news tomorrow
    weekly.mark(found)
    clock.day += timedelta(days=6)
    assert asyncio.run(weekly.next()) is None                    # inside the week
    clock.day += timedelta(days=1)
    again = asyncio.run(weekly.next())                           # a week on: only a pattern not said before
    assert again is None or again["key"] != "workout:hrv"
    db.execute("DELETE FROM health_daily")
    clock.day += timedelta(days=7)
    assert asyncio.run(weekly.next()) is None                    # no data, no line
