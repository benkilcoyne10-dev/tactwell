""""Count down from 5" and "what date is this Friday", in code."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from basil.cos.instant import Instant


async def test_count_down_and_date_of_a_day(clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(datetime(2026, 12, 13, 9, 0, tzinfo=ZoneInfo("America/Chicago")))  # a Sunday
    inst = Instant(clock)
    assert await inst.answer("count down from 5", person=True) == "5, 4, 3, 2, 1."
    assert await inst.answer("count to ten", person=True) == "1, 2, 3, 4, 5, 6, 7, 8, 9, 10."
    for said in ("what date is Friday", "what date is this Friday"):
        assert await inst.answer(said, person=True) == "Friday is December 18.", said
    for said in ("what date is next Friday", "count down from 500"):
        assert await inst.answer(said, person=True) is None, said
