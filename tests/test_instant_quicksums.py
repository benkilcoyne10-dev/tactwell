""""What's double 45?\""""
import pytest

from basil.cos import quicksums
from tests.test_instant import make


@pytest.mark.parametrize("said, reply", [
    ("what's double 45", "That's 90."),
    ("what is triple 1,200", "That's 3,600."),
    ("what's a third of 90", "That's 30."),
    ("what's a third of 100", "About 33.33."),
    ("how much is three quarters of 80", "That's 60."),
    ("what's 5 foot 11 in centimeters", "5 foot 11 is 180.34 centimeters."),
    ("what is 6 feet 2 inches in inches?", "6 foot 2 is 74 inches."),
    ("convert 5'9 to meters", "5 foot 9 is 1.75 meters."),
    ("how many tablespoons in a cup", "1 cup is 16 tablespoons."),
    ("how many teaspoons are in 2 tablespoons", "2 tablespoons is 6 teaspoons."),
    ("how many seconds in a day", "1 day is 86,400 seconds."),
    ("how many hours are there in a week", "1 week is 168 hours."),
])
def test_answers(said: str, reply: str) -> None:
    assert quicksums.answer(said) == reply


@pytest.mark.parametrize("said", [
    "what's double jeopardy",
    "how many cups in a day",
    "how many days in a minute",
    "how many hours in a workday",
    "what's 5 foot 14 in centimeters",
])
def test_left_to_the_model(said: str) -> None:
    assert quicksums.answer(said) is None


async def test_through_basil(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer("Basil, how many tablespoons in a cup?", person=True) == "1 cup is 16 tablespoons."
    assert await inst.answer("how many ounces in a gallon", person=True) == "1 gallon is 128 ounces."


@pytest.mark.parametrize("said, reply", [
    ("what's my pace if i run 3 miles in 24 minutes", "8:00 per mile."),
    ("what is the pace for 5k in 27:30", "5:30 per kilometer."),
    ("what's my pace if I ran 1.5 miles in 11:45?", "7:50 per mile."),
])
def test_pace(said: str, reply: str) -> None:
    assert quicksums.answer(said) == reply


@pytest.mark.parametrize("said", ["what's my pace today", "what's my pace for 0 miles in 10 minutes"])
def test_pace_left_to_the_model(said: str) -> None:
    assert quicksums.answer(said) is None
