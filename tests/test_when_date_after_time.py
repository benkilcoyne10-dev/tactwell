"""Times said before their date, "quarter after", and "tomorrow first thing"."""
from datetime import datetime, timezone

import pytest

from basil.tools.reminders import parse_when

NOW = datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc)  # a Friday


@pytest.mark.parametrize("said, due", [
    ("5 pm on january 5", "2027-01-05 17:00"),
    ("at noon on the 20th", "2026-12-20 12:00"),
    ("at 3:30 pm on dec 15th", "2026-12-15 15:30"),
    ("at quarter after five", "2026-12-11 17:15"),
    ("tomorrow first thing", "2026-12-12 09:00"),
    ("monday morning first thing", "2026-12-14 09:00"),
    ("5pm on friday", "2026-12-18 17:00"),  # unchanged
])
def test_said_this_way(said, due):
    assert parse_when(said, NOW).strftime("%Y-%m-%d %H:%M") == due


@pytest.mark.parametrize("said", ["5 pm on level 3", "5 pm on february 30"])
def test_not_a_date_stays_unread(said):
    with pytest.raises(ValueError):
        parse_when(said, NOW)
