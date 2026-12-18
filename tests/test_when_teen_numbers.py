"""Every spoken number up to 99 works in a timer, and "at 5 30" is half past five."""
from datetime import datetime, timezone

import pytest

from basil.tools.reminders import parse_duration, parse_when

NOW = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("said, minutes", [
    ("thirteen minutes", 13), ("fourteen minutes", 14), ("sixteen minutes", 16), ("seventeen minutes", 17),
    ("eighteen minutes", 18), ("nineteen minutes", 19), ("seventy five minutes", 75), ("eighty minutes", 80),
    ("ninety-five minutes", 95), ("forty five minutes", 45),
])
def test_spoken_numbers(said, minutes):
    assert parse_duration(said) == minutes * 60


@pytest.mark.parametrize("said, due", [
    ("at 5 30", "11 17:30"), ("tomorrow at 7 15", "12 07:15"), ("in thirteen minutes", "11 15:13"),
    ("at seven fifteen", "11 19:15"),  # unchanged
])
def test_when(said, due):
    assert parse_when(said, NOW).strftime("%d %H:%M") == due
