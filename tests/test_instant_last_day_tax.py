"""Last Friday's date, sales tax at a named rate, a random letter and rock paper scissors, in code."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from basil.cos.instant import Instant


async def test_last_day_tax_and_chance(clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(datetime(2026, 12, 13, 9, 0, tzinfo=ZoneInfo("America/Chicago")))  # a Sunday
    inst = Instant(clock)
    assert await inst.answer("what day was last Friday", person=True) == "That was Friday, December 11."
    assert await inst.answer("what day was it last Sunday", person=True) == "That was Sunday, December 6."
    assert await inst.answer("what's the sales tax on 50 dollars at 8 percent", person=True) == "$4.00 tax, $54.00 total."
    assert await inst.answer("tax on $19.99 at 8.375%", person=True) == "$1.67 tax, $21.66 total."
    assert await inst.answer("give me a random letter", person=True) in {f"{c}." for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}
    assert await inst.answer("rock paper scissors", person=True) in ("Rock.", "Paper.", "Scissors.")
    for said in ("what's the sales tax on 50 dollars", "what day was last Christmas"):
        assert await inst.answer(said, person=True) is None, said
