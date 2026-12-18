from datetime import datetime

import pytest

from basil.cos.instant import _TIME_SINCE, _since


@pytest.mark.parametrize("said,minutes", [
    ("how long since noon", 180), ("how long has it been since 9 am", 360), ("how long since midnight", 900),
    ("how many hours since 4 pm", 1380),  # not yet today: yesterday's
    ("how long since 2:30", 30),  # no am or pm: the more recent
    ("how long since 3 pm", None),
])
def test_time_since(said: str, minutes: int | None) -> None:
    m = _TIME_SINCE.match(said)
    assert m and _since(m.group("when"), datetime(2026, 12, 13, 15, 0)) == minutes


def test_a_date_or_an_event_is_not_a_clock_time() -> None:
    assert not _TIME_SINCE.match("how long since my last workout")
