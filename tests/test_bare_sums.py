"""A sum or conversion said without "what's" in front."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("square root of 144", "That's 12."),
    ("12 squared", "That's 144."),
    ("200 pounds in kilos", "200 pounds is 90.72 kilos."),
    ("5 miles to kilometers", "5 miles is 8.05 kilometers."),
])
async def test_bare(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["10 minutes to midnight", "2 cups in the sink"])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
