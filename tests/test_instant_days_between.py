""""How many days between March 3rd and April 10th?\""""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("how many days between march 3rd and april 10th", "38 days."),
    ("Basil, how many days are there from June 1 to June 2?", "1 day."),
    ("how many days between august 1st and august 22nd", "21 days."),
    ("how many days from december 25 to january 1", "7 days."),  # into the next year
])
async def test_answers(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", [
    "how many days between february 30 and march 3",
    "how many days between my birthday and christmas",
])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
