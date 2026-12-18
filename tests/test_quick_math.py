"""'What's 15 percent of 80', answered in code."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said,reply", [
    ("what's 15 percent of 80", "That's 12."),
    ("what is 18% of $64.50", "That's $11.61."),
    ("Basil, what's 12 times 8?", "That's 96."),
    ("how much is 1,200 plus 350", "That's 1,550."),
    ("what's 10 minus 25", "That's -15."),
    ("calculate 100 divided by 3", "About 33.3333."),
    ("what's 2.5 x 4", "That's 10."),
    ("what's 7 divided by 0", "You can't divide by zero."),
])
async def test_sums(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=False) == reply


@pytest.mark.parametrize("said", ["what is 9/11", "what's 10 - 3", "what is 24 7",
                                  "what's $5 plus $3", "what's 15 percent of my paycheck"])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
