"""Sleep debt: the last seven real nights against his own usual, and when the evening look-ahead mentions it."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from basil.cos.bedtime import bedtime_target, sleep_debt
from basil.integrations.health import HealthStore
from tests.conftest import CHICAGO

TODAY = date(2026, 11, 27)


def _nights(db: Any, recent: list[float], usual: float = 7.0, source: str = "garmin") -> None:
    store = HealthStore(db)
    for n in range(8, 28):  # three weeks of ordinary nights set the usual
        store.upsert_daily((TODAY - timedelta(days=n)).isoformat(), source=source, sleep_hours=usual)
    for i, hours in enumerate(recent):  # the last few nights, newest last
        store.upsert_daily((TODAY - timedelta(days=len(recent) - 1 - i)).isoformat(), source=source, sleep_hours=hours)


def test_behind_ahead_and_even(db) -> None:  # type: ignore[no-untyped-def]
    _nights(db, [6.0, 5.5, 6.2, 5.8, 6.5, 6.0, 5.4])
    debt = sleep_debt(db, TODAY)
    assert debt is not None and debt["debt_h"] == 7.6 and debt["usual_h"] == 7.0
    assert debt["text"] == "7.6 h behind your usual over the last 7 nights"
    assert [n["delta"] for n in debt["nights"]][:2] == [-1.0, -1.5]


def test_too_few_nights_or_only_samples_say_nothing(db) -> None:  # type: ignore[no-untyped-def]
    _nights(db, [6.0, 6.0, 6.0], source="demo")
    assert sleep_debt(db, TODAY) is None  # the simulator's samples never count


def test_the_look_ahead_mentions_it_only_when_deep_and_tomorrow_is_early(db) -> None:  # type: ignore[no-untyped-def]
    _nights(db, [6.0, 5.5, 6.2, 5.8, 6.5, 6.0, 5.4])
    now = datetime(2026, 11, 27, 20, 30, tzinfo=CHICAGO)
    early = [{"title": "Frontier install", "start": "2026-11-28T08:00:00-06:00", "end": "2026-11-28T12:00:00-06:00"},
             {"title": "Move help", "start": "2026-11-28T12:00:00-06:00", "end": "2026-11-28T17:00:00-06:00"}]
    line = bedtime_target(db, early, now)  # battery unknown, but a week 7.6 h short counts
    assert line is not None and line["text"].startswith(
        "You're 7.6 h behind on sleep this week and tomorrow starts with Frontier install at 8 AM")
    late = [{"title": "Lunch", "start": "2026-11-28T12:00:00-06:00", "end": "2026-11-28T13:00:00-06:00"}]
    assert bedtime_target(db, late, now) is None  # tomorrow doesn't set the wake time: nothing to say
