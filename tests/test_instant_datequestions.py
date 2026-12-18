""""What day is March 3rd?\""""
from datetime import date

import pytest

from basil.cos import datequestions
from tests.test_instant import make

FRIDAY = date(2026, 12, 11)


@pytest.mark.parametrize("said, reply", [
    ("what day of the week is march 3rd", "March 3, 2027 is a Wednesday."),
    ("what day is the 25th of december", "December 25 is a Friday."),
    ("what day is December 11?", "December 11 is a Friday."),
    ("how many days left in the month", "20 days left in December after today."),
    ("how many days are left in this month", "20 days left in December after today."),
    ("how many weeks are left in the year", "2 weeks and 6 days left in 2026 after today."),
    ("what week of the year is it", "It's week 50."),
    ("how many days until the weekend", "The weekend starts tomorrow."),
    ("is it the weekend", "No, it's Friday."),
    ("how many days are in february", "February 2027 has 28 days."),
    ("how many days in December", "December has 31 days."),
    ("how many days are in this month", "December has 31 days."),  # was answered with the days left
    ("how many days in the month", "December has 31 days."),
    ("how many days are there left in the month", "20 days left in December after today."),
    ("how many days until the end of the month", "20 days left in December after today."),
    ("how many more days till the end of this month", "20 days left in December after today."),
    ("what day of the year is it", "It's day 345 of 2026."),
    ("what quarter are we in", "It's the fourth quarter."),
    ("what day was it 3 days ago", "That was Tuesday, December 8."),
    ("what was the date two weeks ago", "That was Friday, November 27."),
])
def test_answers(said: str, reply: str) -> None:
    assert datequestions.answer(said, FRIDAY) == reply


@pytest.mark.parametrize("today, reply", [
    (date(2026, 12, 7), "5 days until Saturday."),
    (date(2026, 12, 12), "It's the weekend now."),
])
def test_weekend(today: date, reply: str) -> None:
    assert datequestions.answer("how long until the weekend", today) == reply


@pytest.mark.parametrize("said", [
    "what day is february 30",
    "what day is march 3rd practice",
    "what day was it when we moved",
    "is it a long weekend",
    "how many days left in the season",
])
def test_left_to_the_model(said: str) -> None:
    assert datequestions.answer(said, FRIDAY) is None


async def test_through_basil(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer("Basil, what week of the year is it?", person=True) == "It's week 48."


@pytest.mark.parametrize("said", [
    "how old is someone born in 1994",
    "how old are you if you were born in 1994",
    "how old would somebody be if they were born in 1994",
])
def test_age(said: str) -> None:
    assert datequestions.answer(said, FRIDAY) == "31 or 32, depending on whether the birthday has passed."


@pytest.mark.parametrize("said", ["how old is the house, born in 1994", "how old is someone born in 2030"])
def test_age_left_to_the_model(said: str) -> None:
    assert datequestions.answer(said, FRIDAY) is None


async def test_how_long_until_my_next_reminder(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst = make(db, clock)[0]
    assert await inst.answer("how long until my next reminder", person=True) == "No reminders set."
