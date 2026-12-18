"""'What's 7 squared plus 1', 'the sum of 4 5 and 6'."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("what's 7 squared plus 1", "That's 50."),
    ("what's 100 minus 2 cubed", "That's 92."),
    ("what's 7 squared", "That's 49."),
    ("what's 2 to the 10th", "That's 1,024."),
    ("what's the sum of 4 5 and 6", "That's 15."),
    ("what's the sum of 1,000, 200 and 30", "That's 1,230."),
    ("what's the product of 6 and 7", "That's 42."),
    ("what is the difference between 90 and 34?", "That's 56."),
    ("what's the difference between 34 and 90", "That's 56."),
])
async def test_small_math_words(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", [
    "what's the difference between a latte and a flat white",
    "what's the sum of my expenses",
    "add 7 squared to my list",
])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert "That's" not in (await inst.answer(said, person=True) or "")
