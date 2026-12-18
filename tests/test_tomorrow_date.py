"""'What day is tomorrow'."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said", ["what day is tomorrow", "what's the date tomorrow", "what day is it tomorrow",
                                  "what is tomorrow's date"])
async def test_tomorrow(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == "Tomorrow is Friday, November 27."
