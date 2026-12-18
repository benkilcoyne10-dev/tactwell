"""'How do you spell necessary'."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said", ["how do you spell necessary", "Hey Basil, how do I spell necessary?",
                                  "spell the word necessary"])
async def test_spells(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert (await inst.answer(said, person=True)).lower() == "necessary: n, e, c, e, s, s, a, r, y."


@pytest.mark.parametrize("said", ["spell check my email", "how do you spell her last name", "spell it"])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
