"""Day words that moved: a summary written Thursday, read Friday, says what it means on Friday."""
from __future__ import annotations

from datetime import date

from basil.relative_days import shift_relative

THU, FRI, SAT = date(2026, 11, 26), date(2026, 11, 27), date(2026, 11, 28)


def test_the_flight_email_read_on_the_travel_day() -> None:
    said = "Check-in is open for tomorrow's flight, AA 4482 from Denver at 5:33 PM via Chicago O'Hare to Springfield."
    assert shift_relative(said, THU, FRI) == ("Check-in is open for today's flight, AA 4482 from Denver at 5:33 PM "
                                              "via Chicago O'Hare to Springfield.")
    assert shift_relative(said, THU, SAT).startswith("Check-in is open for Friday's flight")


def test_each_word_and_its_capital() -> None:
    assert shift_relative("Tomorrow at 9 AM; today it's closed.", THU, FRI) == "Today at 9 AM; Thursday it's closed."
    assert shift_relative("Kevin says he'll call tonight.", THU, FRI) == "Kevin says he'll call Thursday night."
    assert shift_relative("Due tonight", THU, THU) == "Due tonight"  # written today: nothing moved
    assert shift_relative("Sent this morning, due yesterday", THU, FRI) == "Sent Thursday morning, due Wednesday"
    assert shift_relative("Lands tonight", date(2026, 11, 25), THU) == "Lands Wednesday night"


def test_parts_of_the_day_read_naturally() -> None:
    assert shift_relative("Open the check-in email tomorrow morning", THU, FRI) == "Open the check-in email this morning"
    assert shift_relative("Pack tomorrow night", THU, FRI) == "Pack tonight"
    assert shift_relative("Call Dana tomorrow afternoon", THU, SAT) == "Call Dana Friday afternoon"
    assert shift_relative("Tomorrow morning: the install", date(2026, 11, 25), THU) == "This morning: the install"


def test_far_dates_and_odd_clocks() -> None:
    assert shift_relative("pickup tomorrow", date(2026, 11, 1), FRI) == "pickup Mon Nov 2"
    assert shift_relative("pickup tomorrow", FRI, THU) == "pickup tomorrow"  # a clock that went back changes nothing
    assert shift_relative("", THU, FRI) == ""
    assert shift_relative("Todayish and tomorrows stay put", THU, FRI) == "Todayish and tomorrows stay put"
