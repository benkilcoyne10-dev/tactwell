import pytest

from basil.cos.instant import _TIME_LATER
from basil.cos.quicksums import answer


@pytest.mark.parametrize("said,reply", [
    ("what's the remainder of 17 divided by 5", "The remainder is 2."),
    ("what is the remainder when you divide 1,000 by 7", "The remainder is 6."),
    ("what's the remainder of 5 divided by 0", None),
    ("round 3.7", "That's 4."),
    ("round 2.5", "That's 3."),
    ("round 1,249 to the nearest hundred", "That's 1,200."),
    ("round up the cows", None),
    ("what's 12 dozen", "That's 144."),
    ("how much is half a dozen", "That's 6."),
])
def test_small_sums(said: str, reply: str | None) -> None:
    assert answer(said) == reply


def test_minutes_from_now_is_a_time() -> None:
    m = _TIME_LATER.match("what's 15 minutes from now")
    assert m and m.group("c") == "15 minutes"
    assert not _TIME_LATER.match("what's 30 days from now")


def test_percent_keeps_the_unit_and_and_a_half_times() -> None:
    from basil.cos import quicksums

    assert quicksums.answer("what's 70 percent of 200 pounds?") == "That's 140 pounds."
    assert quicksums.answer("85% of 315 lbs") == "That's 267.75 pounds."
    assert quicksums.answer("what's 1 and a half times 180") == "270."
    assert quicksums.answer("what's two and a half times 40") == "100."
    assert quicksums.answer("what's 70 percent of 200 people") is None


def test_calories_in_macros() -> None:
    from basil.cos import quicksums

    assert quicksums.answer("how many calories in 200 grams of protein") == "200 grams of protein is about 800 calories."
    assert quicksums.answer("how many calories are in 30 g of fat?") == "30 grams of fat is about 270 calories."
    assert quicksums.answer("how many calories in 200 grams of chicken") is None
