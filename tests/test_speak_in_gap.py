"""Speak in the gap: non-urgent spoken notices wait out a call or meeting; urgent ones and reminders never do."""
from __future__ import annotations

import asyncio

from basil.cos import checkins
from basil.cos.flying import FlightQuiet
from tests.support_burst import make


def busy_until(n):
    state = {"busy": True}
    n.busy = lambda: state["busy"]
    return state


async def test_waits_for_the_break_then_says_one_line(db, bus, monkeypatch):
    monkeypatch.setattr(checkins, "GAP_POLL_S", 0.01)
    n, said = make(db, bus, window=0.01)
    state = busy_until(n)
    await n.notify("heads_up", "Package is out for delivery.")
    await n.notify("checkin", "Email from Irma")
    await asyncio.sleep(0.05)
    assert said == []
    state["busy"] = False
    await asyncio.sleep(0.05)
    assert said == ["2 things came in while you were busy. Package is out for delivery. Email from Irma."]


async def test_after_the_cap_it_goes_to_the_screen_and_phone(db, bus, recorder, monkeypatch):
    monkeypatch.setattr(checkins, "GAP_POLL_S", 0.01)
    monkeypatch.setattr(checkins, "GAP_CAP_S", 0.03)
    n, said = make(db, bus, window=0.01)
    busy_until(n)
    await n.notify("heads_up", "Snow at 3 PM")
    await asyncio.sleep(0.15)
    assert said == []
    assert [e["spoken"] for e in recorder.of("notification")] == [False]


async def test_urgent_and_reminders_never_wait(db, bus):
    n, said = make(db, bus)
    busy_until(n)
    await n.notify("reminder", "Call the county at 3")
    await n.notify("anomaly", "Water sensor wet", urgent=True)
    assert said == ["Call the county at 3", "Water sensor wet"]


async def test_bedtime_during_the_wait_holds_it(db, bus):
    n, said = make(db, bus)
    await n.notify("heads_up", "Snow at 3 PM")
    n.quiet_start, n.quiet_end = "13:00", "15:00"  # the frozen clock reads 14:00
    out = await n.flush()
    assert said == [] and out[0]["held_for_quiet"] is True
    assert [r["text"] for r in n.held()] == ["Snow at 3 PM"]


async def test_a_meeting_is_a_timed_event_with_other_people(db, bus):
    n, _ = make(db, bus)

    class Cal:
        name = "google"

        async def events(self, start, end):
            day = "2026-12-02T"
            return [{"start": day + "13:30:00-06:00", "end": day + "14:30:00-06:00", "attendees": ["a@b.c"]},
                    {"start": day + "15:00:00-06:00", "end": day + "16:00:00-06:00", "attendees": []}]

    flight = FlightQuiet(db, n.clock, Cal(), n)
    await flight.refresh(force=True)
    assert flight.in_meeting() is True
    assert flight.in_meeting(n.clock.now().replace(hour=15, minute=30)) is False
