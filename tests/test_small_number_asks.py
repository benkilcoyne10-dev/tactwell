"""'What's 17 mod 4', 'is 91 prime'."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("what's 17 mod 4", "That's 1."),
    ("what's 5 factorial?", "That's 120."),
    ("is 91 prime", "No, 91 is 7 times 13."),
    ("is 97 a prime number", "Yes, 97 is prime."),
    ("is 2 prime", "Yes, 2 is prime."),
    ("is 1 prime", "No, 1 isn't prime."),
])
async def test_small_number_asks(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["what's 17 mod 0", "what's 40 factorial", "is amazon prime worth it"])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert not await inst.answer(said, person=True)
