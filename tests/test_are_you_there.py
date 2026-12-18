import pytest

from basil.cos.instant import Instant


@pytest.mark.parametrize("said", ["are you there?", "Basil, can you hear me", "you still there", "are you awake"])
async def test_a_sound_check_is_answered_at_once(clock, said: str) -> None:  # type: ignore[no-untyped-def]
    assert await Instant(clock).answer(said, person=True) == "I'm here."


@pytest.mark.parametrize("said,person", [("are you there", False), ("are you there on friday", True)])
async def test_anything_else_is_not_a_sound_check(clock, said: str, person: bool) -> None:  # type: ignore[no-untyped-def]
    assert await Instant(clock).answer(said, person=person) is None
