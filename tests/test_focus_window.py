"""Best focus window: from his own history and today's free gaps; a scheduled block starts on its own."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from basil.clock import Clock
from basil.cos.focus import FocusMode
from basil.cos.focuswindow import best_window, hour_weights
from tests.conftest import CHICAGO

DAY = datetime(2026, 12, 3, 7, 30, tzinfo=CHICAGO)


def _ev(h0: int, m0: int, h1: int, m1: int) -> dict[str, Any]:
    return {"title": "x", "start": f"2026-12-03T{h0:02d}:{m0:02d}:00-06:00", "end": f"2026-12-03T{h1:02d}:{m1:02d}:00-06:00"}


def test_his_hours_win() -> None:
    done = [DAY.replace(hour=14, minute=10) - timedelta(days=d) for d in range(6)]  # he finishes things around 2
    w = hour_weights(done, [(DAY.replace(hour=14, minute=0) - timedelta(days=1),
                             DAY.replace(hour=15, minute=30) - timedelta(days=1))])
    assert w[14] == 7.0 and w[15] == 0.5
    events = [_ev(8, 0, 9, 50), _ev(11, 30, 13, 0)]
    s, e = best_window(DAY, events, w)
    assert (s.hour, e.hour) == (14, 16)  # the afternoon gap, two hours from his best hour


def test_thin_history_means_late_morning_and_low_readiness_an_hour() -> None:
    events = [_ev(8, 0, 9, 50), _ev(11, 30, 13, 0)]
    s, e = best_window(DAY, events, {})
    assert s == DAY.replace(hour=9, minute=50) and e == DAY.replace(hour=11, minute=30)  # 9:50–11:30
    s, e = best_window(DAY, events, {}, readiness=30)
    assert (e - s) == timedelta(hours=1)


def test_a_flight_books_the_trip_to_the_airport() -> None:
    """Travel day: a 5:33 PM flight means leaving around 3, so 3:20-5:20 is never the focus window."""
    now = datetime(2026, 11, 27, 8, 55, tzinfo=CHICAGO)
    events = [{"title": "Meditate", "start": "2026-11-27T09:40:00-06:00", "end": "2026-11-27T09:50:00-06:00"},
              {"title": "Flight to Chicago (AA 4482)", "start": "2026-11-27T17:33:00-06:00",
               "end": "2026-11-27T19:52:00-06:00"}]
    w = {17: 3.0, 16: 2.0}  # his best hours are late afternoon, but today he's on the way to the airport
    s, e = best_window(now, events, w)
    assert e <= datetime(2026, 11, 27, 15, 3, tzinfo=CHICAGO)  # done before he has to leave


def test_no_gap_no_window() -> None:
    events = [_ev(8, 0, 12, 0), _ev(12, 20, 21, 0)]
    assert best_window(DAY, events, {}) is None


async def test_a_scheduled_block_starts_on_time(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(DAY)
    focus = FocusMode(db, clock)
    focus.schedule(DAY.replace(hour=9, minute=50), DAY.replace(hour=11, minute=30), "Focus window")
    await focus.tick()
    assert not focus.active()  # not yet
    clock.freeze(DAY.replace(hour=9, minute=51))
    await focus.tick()
    status = focus.status()
    assert status["active"] and status["label"] == "Focus window" and status["minutes_left"] == 99  # 9:51 to 11:30
    assert focus.scheduled() is None  # used up
