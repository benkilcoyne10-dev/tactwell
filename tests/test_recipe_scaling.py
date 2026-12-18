import pytest

from basil.cos.quicksums import answer


@pytest.mark.parametrize("said,reply", [
    ("what's half of 3/4 cup", "That's 3/8 cup."),
    ("half of three quarters of a cup", "That's 3/8 cup."),
    ("what's half of a third of a cup?", "That's 1/6 cup."),
    ("what's double 1 and a half cups", "That's 3 cups."),
    ("half of 3 and a quarter cups", "That's 1 and 5/8 cups."),
    ("triple 2/3 cup", "That's 2 cups."),
    ("what's half of 1 and a half teaspoons", "That's 3/4 teaspoon."),
    ("what's a third of 1 cup", "That's 1/3 cup."),
    ("half of 3/0 cup", None),
    ("half of the cup", None),
])
def test_recipe_scaling(said: str, reply: str | None) -> None:
    assert answer(said) == reply
