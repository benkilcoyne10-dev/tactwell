"""'What time is it in London'."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("what time is it in London", "It's 4:00 PM in London."),
    ("Hey Basil, what's the time in New York?", "It's 11:00 AM in New York."),
    ("what time is it in Tokyo right now", "It's 1:00 AM tomorrow in Tokyo."),
    ("what time is it in Hawaii", "It's 6:00 AM in Hawaii."),
])
async def test_world_time(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)  # frozen at 10:00 AM Central, Nov 26
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said", ["what time is it in Springfield", "what time is it in the game"])
async def test_unknown_place_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
