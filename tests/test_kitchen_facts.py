"""Egg times, rice water and safe meat temperatures are answered in code."""
import pytest

from basil.cos.quicksums import answer


@pytest.mark.parametrize("said, reply", [
    ("how long to boil an egg", "About 10 to 12 minutes for hard boiled, then into cold water."),
    ("how long do I soft boil eggs?", "About 6 minutes in boiling water, then into cold water."),
    ("how much water should I put in for 2 cups of rice", "About 4 cups of water for white rice."),
    ("how much water for one cup of brown rice", "About 2.5 cups of water for brown rice."),
    ("what temperature should chicken be", "165 degrees Fahrenheit inside."),
    ("what temp does pork need to reach", "145 degrees Fahrenheit inside, then rest it 3 minutes."),
    ("how long to boil pasta", None),
    ("what temperature should the living room be", None),
])
def test_kitchen(said: str, reply: str | None) -> None:
    assert answer(said) == reply
