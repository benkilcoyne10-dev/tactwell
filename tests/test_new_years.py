"""New Year's, however it's said. The test clock is Thursday, November 26, 2026."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("how many days until new year's", "36 days until Friday, January 1."),
    ("how many days until new years day", "36 days until Friday, January 1."),
    ("how many days until new years eve", "35 days until Thursday, December 31."),
    ("how many days until new year's eve", "35 days until Thursday, December 31."),
    ("how many days until christmas", "29 days until Friday, December 25."),
])
async def test_countdown(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


async def test_when_is(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer("when is new year's", person=True) == "New Year's is Friday, January 1."
