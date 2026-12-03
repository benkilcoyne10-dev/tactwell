"""Screen check, Nov 30: Today read "Only 1 min between DUE: ENGL ... and DUE: IPC ...": deadlines aren't meetings."""
from __future__ import annotations

from datetime import datetime

from basil.cos.dayread import read_day
from tests.conftest import CHICAGO


def _event(title: str, start: str, end: str) -> dict:
    return {"title": title, "start": f"2026-11-30T{start}:00-06:00", "end": f"2026-11-30T{end}:00-06:00",
            "all_day": False}


def test_two_deadlines_the_same_night_are_no_squeeze() -> None:
    now = datetime(2026, 11, 30, 7, 0, tzinfo=CHICAGO)
    due = [_event("DUE: ENGL outline", "22:00", "22:59"), _event("DUE: IPC worksheet", "23:00", "23:59")]
    out = read_day(now, due)
    assert not [f for f in out["facts"] if f["kind"] == "tight"] and "2 things on today" in out["text"]


def test_real_meetings_are_still_flagged_even_with_a_deadline_between() -> None:
    now = datetime(2026, 11, 30, 7, 0, tzinfo=CHICAGO)
    events = [_event("Clerk call", "09:00", "09:50"), _event("DUE: form", "09:50", "09:55"),
              _event("SBDC meeting", "10:00", "11:00")]
    tight = [f for f in read_day(now, events)["facts"] if f["kind"] == "tight"]
    assert tight and tight[0]["text"] == "only 10 min between Clerk call and SBDC meeting"
