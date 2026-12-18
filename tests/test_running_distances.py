"""'What's 5k in miles', 'a marathon in miles', '6 foot 2 in cm'."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("what's 5k in miles", "5 kilometers is 3.11 miles."),
    ("what's a marathon in miles", "A marathon is 26.2 miles."),
    ("how many kilometers is a half marathon", "A half marathon is 21.1 kilometers."),
    ("how tall is 6 foot 2 in centimeters", "6 foot 2 is 188 centimeters."),
])
async def test_running_and_height(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["how long is a marathon", "what's 5k in dollars"])
async def test_others_go_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
