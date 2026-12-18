""""When is Thanksgiving?\""""
from datetime import date

import pytest

from basil.cos import holidays
from tests.test_instant import make

TODAY = date(2026, 12, 11)


@pytest.mark.parametrize("said, reply", [
    ("when is thanksgiving", "Thanksgiving is Thursday, November 25, 2027."),
    ("when is thanksgiving this year", "Thanksgiving was Thursday, November 26."),
    ("when's easter", "Easter is Sunday, March 28, 2027."),
    ("what day is mother's day", "Mother's Day is Sunday, May 9, 2027."),
    ("when is mothers day", "Mother's Day is Sunday, May 9, 2027."),
    ("when is father’s day", "Father's Day is Sunday, June 20, 2027."),
    ("when is memorial day", "Memorial Day is Monday, May 31, 2027."),
    ("when is labor day", "Labor Day is Monday, September 6, 2027."),
    ("when is mlk day", "Martin Luther King Day is Monday, January 18, 2027."),
    ("how many days until valentine's day", "65 days until Valentine's Day, Sunday, February 14, 2027."),
    ("how many weeks until the fourth of july", "29 weeks and 2 days until The Fourth of July, Sunday, July 4, 2027."),
    ("when does daylight saving time start", "The clocks go forward an hour on Sunday, March 14, 2027, at 2 AM."),
    ("when does daylight savings end", "The clocks go back an hour on Sunday, November 7, 2027, at 2 AM."),
    ("when do the clocks change", "The clocks go forward an hour on Sunday, March 14, 2027, at 2 AM."),
])
def test_answers(said: str, reply: str) -> None:
    assert holidays.answer(said, TODAY) == reply


@pytest.mark.parametrize("year, day", [(2025, date(2025, 4, 20)), (2027, date(2027, 3, 28)), (2038, date(2038, 4, 25))])
def test_easter(year: int, day: date) -> None:
    assert holidays._easter(year) == day


def test_on_the_day() -> None:
    assert holidays.answer("when is halloween", date(2026, 10, 31)) == "Halloween is today."


@pytest.mark.parametrize("said", [
    "when is thanksgiving break",
    "what should i get mom for mother's day",
    "when is thanksgiving next year",
    "when does daylight saving time start in europe",
])
def test_left_to_the_model(said: str) -> None:
    assert holidays.answer(said, TODAY) is None


async def test_through_basil(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer("Basil, when is Thanksgiving?", person=True) == "Thanksgiving is today."
    assert (await inst.answer("how many days until christmas", person=True)).startswith("29 days until")


@pytest.mark.parametrize("said,today,reply", [
    ("when is the next holiday", date(2026, 12, 13), "The next holiday is Christmas, Friday, December 25."),
    ("What's the next holiday?", date(2026, 12, 26), "The next holiday is New Year's Day, Friday, January 1, 2027."),
    ("what holiday is next", date(2026, 10, 31), "The next holiday is Halloween, today."),
    ("how many days until the next holiday", date(2026, 12, 24), "1 day until Christmas, Friday, December 25."),
])
def test_the_next_holiday(said, today, reply):
    assert holidays.answer(said, today) == reply


def test_next_holiday_abroad_is_the_models():
    assert holidays.answer("when is the next holiday in canada", date(2026, 12, 13)) is None


def test_is_it_a_holiday() -> None:
    from datetime import date

    from basil.cos import holidays

    eve = date(2026, 12, 24)  # a Thursday
    assert holidays.answer("is tomorrow a holiday?", eve) == "Yes, Friday, December 25 is Christmas."
    assert holidays.answer("is friday a holiday", eve) == "Yes, Friday, December 25 is Christmas."
    assert holidays.answer("is today a holiday", eve) == (
        "No, Thursday, December 24 isn't. The next holiday is Christmas, Friday, December 25.")
    assert holidays.answer("is friday a holiday party", eve) is None
