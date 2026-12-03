"""Watch-off days: a finished day with a tiny step count is a gap (watch off or charging), never a lazy day:
not in the 7-day step average, a gap in the trend line, and named as such for the Rewind diary."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from basil.integrations.health import HealthStore, watch_off
from basil.trends import trends

TODAY = date(2026, 12, 10)


class NoUsage:
    def summary(self, days):  # type: ignore[no-untyped-def]
        return {"days": []}


def seed(db, steps_by_back):  # type: ignore[no-untyped-def]
    store = HealthStore(db)
    for back, steps in steps_by_back.items():
        store.upsert_daily((TODAY - timedelta(days=back)).isoformat(), source="garmin", steps=steps, sleep_hours=7)
    return store


def test_rule():
    assert watch_off(312, "2026-12-09", "2026-12-10")
    assert not watch_off(312, "2026-12-10", "2026-12-10")  # today is still going
    assert not watch_off(8200, "2026-12-09", "2026-12-10")
    assert not watch_off(None, "2026-12-09", "2026-12-10")


def test_average_skips_watch_off_days_and_lists_them(db) -> None:  # type: ignore[no-untyped-def]
    store = seed(db, {0: 4000, 1: 9000, 2: 240, 3: 11000, 4: 10000})
    s = store.summary(TODAY)
    assert s["baseline_7d"]["steps"] == 10000.0  # not 7560 with the 240-step day in it
    assert s["watch_off_days"] == [(TODAY - timedelta(days=2)).isoformat()]


def test_trend_line_has_a_gap_not_a_dip(db) -> None:  # type: ignore[no-untyped-def]
    seed(db, {0: 900, 1: 9000, 2: 240})
    t = trends(db, NoUsage(), TODAY)
    assert t["steps"][-3:] == [None, 9000, 900]  # today's 900 by morning is real, not a watch-off
    assert t["watch_off"] == [(TODAY - timedelta(days=2)).isoformat()]


async def test_rewind_names_it_instead_of_counting_it(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.rewind import Rewind

    seed(db, {1: 240})
    clock.freeze(datetime(2026, 12, 10, 9, tzinfo=ZoneInfo("America/Chicago")))
    facts = await Rewind(db, clock).day(TODAY - timedelta(days=1))
    assert "steps" not in facts["body"] and facts["body"]["watch"].startswith("off most of the day")
