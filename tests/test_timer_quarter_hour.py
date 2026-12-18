"""A timer in quarters of an hour."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, start", [
    ("set a timer for a quarter of an hour", "Timer: 15 minutes"),
    ("set a timer for quarter of an hour", "Timer: 15 minutes"),
    ("set a timer for three quarters of an hour", "Timer: 45 minutes"),
])
async def test_quarters(db, clock, said, start) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert (await inst.answer(said, person=True)).startswith(start)
