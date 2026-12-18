"""Sums with their numbers said in words."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said,reply", [
    ("what's fifteen percent of 80", "That's 12."),
    ("what's one hundred divided by four", "That's 25."),
    ("what's half of fifty", "That's 25."),
    ("what's twenty five percent of two", "That's 0.5."),
    ("twenty percent tip on 64 dollars", "A 20% tip is $12.80, $76.80 total."),
])
async def test_number_words(db, clock, said, reply):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["what's one thing I should do", "what's two hundred divided by four"])
async def test_still_the_models(db, clock, said):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
