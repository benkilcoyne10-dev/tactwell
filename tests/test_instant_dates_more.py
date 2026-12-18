"""Weekday counts, dated weekdays and a few more plain asks, answered without the model."""
from datetime import date

import pytest

from basil.cos import datequestions, instant

TODAY = date(2026, 12, 13)  # a Sunday


@pytest.mark.parametrize("said,reply", [
    ("what day was july 4th 1776", "July 4, 1776 was a Thursday."),
    ("what day will december 25 2027 be", "December 25, 2027 will be a Saturday."),
    ("what's the date on friday", "That's Friday, December 18."),
    ("what's the date on sunday", "That's Sunday, December 20."),
    ("how many sundays in january", "January 2027 has 5 Sundays."),
    ("how many fridays are there this month", "December has 4 Fridays."),
    ("what's 300 seconds in minutes", "5 minutes."),
    ("convert 90 seconds to minutes", "1 minute 30 seconds."),
    ("what's 90 minutes in hours", "1 hour 30 minutes."),
    ("how old am i if i was born in 2004", "21 or 22, depending on whether the birthday has passed."),
])
def test_dates(said, reply):
    assert datequestions.answer(said, TODAY) == reply


def test_bad_date_is_left_to_the_model():
    assert datequestions.answer("what day was february 30 2001", TODAY) is None


def test_height():
    m = instant._CONVERT[0].match("how tall is 72 inches in feet")
    assert instant._convert(m) == "72 inches is 6 feet."
