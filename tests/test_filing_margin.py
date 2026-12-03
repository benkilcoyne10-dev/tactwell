"""The school board "file by" day: date math, the shortfall at the pace so far, and what the packet lacks."""
from __future__ import annotations

from datetime import date, datetime

from basil.clock import Clock
from basil.cos.candidacy import Candidacy, file_by_day, filing_margin
from basil.cos.clerk import ClerkPrep
from tests.conftest import CHICAGO

DUE = date(2027, 1, 5)
FORMS = [{"name": "Nomination papers", "status": "todo"}, {"name": "Declaration of Candidacy", "status": "filed"}]


def test_file_by_takes_off_weekends_new_year_and_a_snow_day() -> None:
    assert file_by_day(DUE) == date(2026, 12, 30)  # Jan 4 is the snow day's spare; Jan 1-3 and Dec 31 are closed
    assert file_by_day(DUE, snow_days=0) == date(2027, 1, 4)
    assert file_by_day(DUE, closed=(), snow_days=1) == date(2027, 1, 1)


def test_short_on_the_day_at_the_pace_so_far() -> None:
    out = filing_margin(date(2026, 12, 10), DUE, 30, 125, FORMS)  # 3 a day, 20 more days: 90
    assert (out["per_day_so_far"], out["short"], out["missing"]) == (3.0, 35, ["Nomination papers"])
    assert "File by Wed Dec 30" in out["line"] and "35 short of the 125" in out["line"]
    assert "short" not in filing_margin(date(2026, 12, 10), DUE, 120, 125, FORMS)["line"]  # on pace: nothing to say


def test_unknown_range_no_pace_and_a_passed_day() -> None:
    assert "waits on the clerk" in filing_margin(date(2026, 12, 2), DUE, 5, None, FORMS)["line"]
    early = filing_margin(date(2026, 11, 30), DUE, 0, 125, FORMS)
    assert early["per_day_so_far"] is None and "No pace yet: all 125" in early["line"]
    late = filing_margin(date(2027, 1, 4), DUE, 100, 125, [])
    assert late["short"] == 25 and "has passed" in late["line"] and "Not filed" not in late["line"]


def test_the_card_carries_it(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 3, 9, 0, tzinfo=CHICAGO))
    margin = Candidacy(db, clock, ClerkPrep(db, clock)).kit()["margin"]
    assert margin["file_by"] == "2026-12-30" and len(margin["missing"]) == 3
