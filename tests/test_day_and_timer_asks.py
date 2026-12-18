"""'What day of the week is it', 'what's the day after tomorrow', 'how long have I got on my timer'."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("what day of the week is it", "Thursday, November 26."),
    ("what's the day after tomorrow", "The day after tomorrow is Saturday, November 28."),
    ("what day is the day after tomorrow", "The day after tomorrow is Saturday, November 28."),
    ("what is the day after tomorrow", "The day after tomorrow is Saturday, November 28."),
])
async def test_day(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["how long have I got on my timer", "how long do I have left on the timer"])
async def test_timer(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    await inst.answer("set a timer for 5 minutes", person=True)
    assert "5 minutes" in await inst.answer(said, person=True)
