"""A sale price: "what's 30% off $80"."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("what's 30% off $80", "$56.00, you save $24.00."),
    ("what is 25 percent off 60 dollars", "$45.00, you save $15.00."),
    ("how much is 15% off of $19.99", "$16.99, you save $3.00."),
    ("what's 20 percent off 50", "That's 40."),
])
async def test_answers(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["what's 150% off $80", "what's 30% off at Target"])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
