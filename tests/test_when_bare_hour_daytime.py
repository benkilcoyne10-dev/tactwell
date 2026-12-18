""""Remind me at three" said in the day means the next 3 o'clock that makes sense, never 3 in the night (Dec 16)."""
from __future__ import annotations

from datetime import datetime

import pytest

from basil.tools.reminders import parse_when


@pytest.mark.parametrize(("hour", "said", "due"), [
    (10, "at three", "2026-12-16 15:00"),   # before 3 PM: this afternoon
    (16, "at three", "2026-12-17 15:00"),   # after 3 PM: tomorrow afternoon, not 3 AM
    (19, "at 3", "2026-12-17 15:00"),
    (19, "3:30", "2026-12-17 15:30"),
    (19, "at 7", "2026-12-17 07:00"),       # a morning hour stays the morning
    (16, "at 3 am", "2026-12-17 03:00"),    # said plainly: kept
    (16, "03:00", "2026-12-17 03:00"),
    (1, "at 3", "2026-12-16 03:00"),        # said in the night, for the night
])
def test_a_bare_hour(hour: int, said: str, due: str) -> None:
    assert parse_when(said, datetime(2026, 12, 16, hour, 0)).strftime("%Y-%m-%d %H:%M") == due
