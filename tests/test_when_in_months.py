""""Remind me in a month": the same day next month, or that month's last day."""
from datetime import datetime, timezone

import pytest

from basil.tools.reminders import parse_when


@pytest.mark.parametrize("now,said,due", [
    ((2026, 12, 11), "in a month", (2027, 1, 11, 9)),
    ((2026, 12, 11), "in two months at 5pm", (2027, 2, 11, 17)),
    ((2027, 1, 31), "in 1 month", (2027, 2, 28, 9)),
    ((2026, 3, 15), "in 6 months", (2026, 9, 15, 9)),
])
def test_in_months(now: tuple[int, int, int], said: str, due: tuple[int, int, int, int]) -> None:
    at = datetime(*now, 10, tzinfo=timezone.utc)
    assert parse_when(said, at) == datetime(*due, tzinfo=timezone.utc)


def test_a_year_or_more_out_is_asked_about_not_guessed() -> None:
    with pytest.raises(ValueError):
        parse_when("in 14 months", datetime(2026, 12, 11, 10, tzinfo=timezone.utc))
