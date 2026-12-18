""""What's 3 weeks from Friday": counted from the coming weekday, in code."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from basil.cos.instant import Instant


async def test_span_from_a_day(clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(datetime(2026, 12, 13, 9, 0, tzinfo=ZoneInfo("America/Chicago")))  # a Sunday
    inst = Instant(clock)
    for said, want in (("what's 3 weeks from Friday", "Friday, January 8, 2027"),
                       ("what is the date 10 days after tomorrow", "Thursday, December 24"),
                       ("what date is two weeks from Sunday", "Sunday, December 27")):
        assert await inst.answer(said, person=True) == f"That's {want}.", said
    assert await inst.answer("what's 3 weeks from payday", person=True) is None
