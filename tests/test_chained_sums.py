"""'What's 7 times 8 plus 3'."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("what's 7 times 8 plus 3", "That's 59."),
    ("what is 3 plus 7 times 8", "That's 59."),
    ("calculate 100 divided by 4 minus 5 times 2", "That's 15."),
    ("what's 1,000 plus 250 plus 50?", "That's 1,300."),
    ("how much is 10 minus 2 minus 3", "That's 5."),
    ("what's 5 plus 1 divided by 0", "You can't divide by zero."),
])
async def test_chained_sums(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["2 x 4 x 8", "what's 15 percent of 80 plus 3", "add 5 plus 6 plus milk to my list"])
async def test_not_a_chain(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert "That's" not in (await inst.answer(said, person=True) or "")
