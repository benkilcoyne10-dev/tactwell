"""'What's my timer at'."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said", ["what's my timer at", "what is the timer on?", "what's left on my timer"])
async def test_timer_at(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    await inst.answer("set a timer for 10 minutes", person=True)
    assert "10 minutes" in (await inst.answer(said, person=True) or "")
