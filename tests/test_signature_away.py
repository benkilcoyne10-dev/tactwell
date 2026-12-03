"""Signature what-if: the days the real calendar says the user is away, and the collecting window in the kit."""
from __future__ import annotations

from datetime import date

from basil.cos.candidacy import away_days
from tests.conftest import CHICAGO

EVENTS = [
    {"title": "Flight to Denver (AA 3527)", "start": "2026-12-23T06:00:00-06:00", "end": "2026-12-23T09:10:00-06:00"},
    {"title": "Christmas trip", "start": "2026-12-24", "end": "2026-12-27", "all_day": True},  # 24, 25, 26
    {"title": "Visit the DMV", "start": "2026-12-08T10:00:00-06:00", "end": "2026-12-08T11:00:00-06:00"},  # in town
    {"title": "UA 512 home", "start": "2027-01-04T22:00:00-06:00", "end": "2027-01-05T01:00:00-06:00"},
    {"title": "Board meeting", "start": "2026-12-14T18:00:00-06:00", "end": "2026-12-14T20:00:00-06:00"},
]


def test_away_days_from_flights_and_trips_only() -> None:
    days = away_days(EVENTS, date(2026, 12, 1), date(2027, 1, 4), CHICAGO)
    assert list(days) == ["2026-12-23", "2026-12-24", "2026-12-25", "2026-12-26", "2027-01-04"]
    assert days["2026-12-24"] == "Christmas trip"  # each day says which entry made it an away day


def test_the_kit_carries_the_collecting_window(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.candidacy import Candidacy
    from basil.cos.clerk import ClerkPrep

    kit = Candidacy(db, clock, ClerkPrep(db, clock)).kit()
    assert kit["collect_from"] == "2026-12-01" and kit["collect_by"] == "2027-01-04"
    assert kit["today"] == clock.now().date().isoformat()
