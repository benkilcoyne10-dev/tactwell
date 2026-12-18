"""Tips, splits, halves, squares and roots."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("what's a 20 percent tip on $45", "A 20% tip is $9.00, $54.00 total."),
    ("what is 18% tip on 62.50 dollars", "A 18% tip is $11.25, $73.75 total."),
    ("split $84 three ways", "$28.00 each."),
    ("split 100 dollars between 3 people", "About $33.33 each."),
    ("what's half of 86", "That's 43."),
    ("what is 5 squared", "That's 25."),
    ("what's the square root of 144", "That's 12."),
    ("what's the square root of 2", "About 1.4142."),
])
async def test_answers(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    reply = reply.replace("A 18%", "An 18%")
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["split the bill", "split $84 zero ways", "what's half of my paycheck",
                                  "split my workout three ways"])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
