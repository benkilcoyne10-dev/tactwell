"""A bare "Hey Basil" typed gets "Yes?" in code: no model, no network."""
from __future__ import annotations

import pytest

from basil.cos.instant import Instant, is_bare_wake


@pytest.mark.parametrize("text", ["Hey Basil", "basil?", "Um, hey Basil.", "OK bazil!"])
def test_his_name_alone(text: str) -> None:
    assert is_bare_wake(text)


@pytest.mark.parametrize("text", ["", "hey", "Hey Basil, what time is it", "sweet basil", "Basil's voice", "thanks basil"])
def test_anything_else_is_not(text: str) -> None:
    assert not is_bare_wake(text)


async def test_instant_answers_a_person_only(db, clock) -> None:  # type: ignore[no-untyped-def]
    instant = Instant.__new__(Instant)
    instant._hit = lambda name: None  # type: ignore[method-assign]
    assert await instant.answer("Hey Basil", person=True) == "Yes?"
    assert instant.last_ms >= 0
