"""'Flip a coin', 'roll a die', 'pick a number between 1 and 10'."""
import re

import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("flip a coin", r"(Heads|Tails)\."),
    ("hey Basil, heads or tails?", r"(Heads|Tails)\."),
    ("roll a die", r"[1-6]\."),
    ("roll the dice", r"[1-6]\."),
    ("roll two dice", r"[1-6] and [1-6], \d+\."),
    ("pick a number between 1 and 10", r"([1-9]|10)\."),
    ("give me a random number from 7 to 7", r"7\."),
])
async def test_chance(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert re.fullmatch(reply, await inst.answer(said, person=True))


@pytest.mark.parametrize("said", ["flip a coin on whether I should take the job", "roll out the new site",
                                  "pick a number for my jersey"])
async def test_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) is None
