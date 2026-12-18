"""Coaching times: only inside the user's hours, only free on the calendar, nothing offered if it can't be read."""
from __future__ import annotations

import asyncio
from datetime import datetime

from basil.clock import Clock
from basil.cos.booking import Booking
from tests.conftest import CHICAGO


class Calendar:
    def __init__(self, events=(), broken=False):  # type: ignore[no-untyped-def]
        self.all, self.broken = list(events), broken

    async def events(self, start, end):  # type: ignore[no-untyped-def]
        if self.broken:
            raise OSError("offline")
        return [e for e in self.all if e["start"][:10] == start.date().isoformat()]


def booking(db, calendar=None):  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 10, 9, 0, tzinfo=CHICAGO))  # a Thursday
    return Booking(db, clock, calendar)


def say(b, text, person=True):  # type: ignore[no-untyped-def]
    out = asyncio.run(b.instant(text, person))
    return out and out[0]


def test_open_hours_around_the_calendar(db) -> None:  # type: ignore[no-untyped-def]
    busy = [{"start": "2026-12-15T16:00:00-06:00", "end": "2026-12-15T16:50:00-06:00"},  # Tue: free from 5
            {"start": "2026-12-17T15:00:00-06:00", "end": "2026-12-17T18:30:00-06:00"}]  # Thu: under an hour left
    b = booking(db, Calendar(busy))
    assert say(b, "what times can I offer?").startswith("I don't know your coaching hours yet")
    assert say(b, "Basil, my coaching hours are Tuesdays and Thursdays 4 to 7") == (
        "Saved: coaching Tuesdays and Thursdays, 4 PM to 7 PM.")
    say(b, "my booking link is https://cal.example/sam")
    assert say(b, "suggest coaching times") == (
        "I can do Tuesday Dec 15 at 5 PM, Tuesday Dec 22 at 4 PM or Thursday Dec 24 at 4 PM. "
        "Or pick a time here: https://cal.example/sam")


def test_mornings_clearing_a_day_and_bad_ranges(db) -> None:  # type: ignore[no-untyped-def]
    b = booking(db, Calendar())
    assert say(b, "my coaching hours are Saturdays 9 to noon") == "Saved: coaching Saturdays, 9 AM to 12 PM."
    assert say(b, "my coaching hours are Sundays 6pm to 5pm").startswith("I didn't save that")
    assert list(b.hours()) == ["5"]
    say(b, "no coaching on Saturdays")
    assert b.hours() == {}


def test_no_calendar_means_no_times(db) -> None:  # type: ignore[no-untyped-def]
    b = booking(db)
    assert say(b, "my coaching hours are weekdays 4 to 7", person=False) is None
    say(b, "my coaching hours are weekdays 4 to 7")
    assert "isn't connected" in say(b, "when can I take a client?")
    b.google = Calendar(broken=True)
    assert say(b, "when can I take a client?") == "I couldn't read your calendar just now."
