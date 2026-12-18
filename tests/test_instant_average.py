""""What's the average of 80, 90 and 95?\""""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("what's the average of 80, 90 and 95", "About 88.3333."),
    ("what is the mean of 4 and 10", "That's 7."),
    ("Basil, what's the average of 70, 80, 90, and 100?", "That's 85."),
    ("calculate the average of 1,000 and 2,000", "That's 1,500."),
])
async def test_answers(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["what's the average of 80", "what's the average of my sleep and steps"])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
