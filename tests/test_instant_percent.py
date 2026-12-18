"""A score as a percent: "what percent is 42 out of 50"."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("what percent is 42 out of 50", "84%."),
    ("what's 42 out of 50 as a percentage", "84%."),
    ("17 out of 20 as a percent", "85%."),
    ("12 is what percent of 80", "15%."),
    ("what percentage is 2 of 3", "About 66.7%."),
    ("what percent is 5 out of 0", "You can't divide by zero."),
])
async def test_answers(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["what percent of my budget is left", "2 out of 3 ain't bad"])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None


async def test_percent_of_spoken_dollars(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer("what's 20 percent of 45 dollars", person=True) == "That's $9.00."
