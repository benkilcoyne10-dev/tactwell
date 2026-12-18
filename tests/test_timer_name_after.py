"""The name after the word "timer": "set a five minute timer for pasta"."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, start", [
    ("set a five minute timer for pasta", "Pasta timer: 5 minutes"),
    ("set a 10 minute timer for the eggs", "Eggs timer: 10 minutes"),
    ("start a 20-minute timer called laundry", "Laundry timer: 20 minutes"),
])
async def test_named(db, clock, said, start) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert (await inst.answer(said, person=True)).startswith(start)


@pytest.mark.parametrize("said", ["set a 5 minute timer for me", "set a 5 minute timer for 6 pm"])
async def test_not_a_name(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
