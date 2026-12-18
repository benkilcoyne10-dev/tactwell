"""Three dismissals in a row raise a kind's bar for a week; one act lifts it."""
from __future__ import annotations

import asyncio

from basil.clock import Clock
from basil.cos.checkins import Notifier
from basil.cos.risingbar import BAR, WEEK_S, RisingBars
from basil.events import EventBus

VAGUE = "Hope your day is going well."
SPECIFIC = "Your 3 PM flight to Denver is delayed 40 minutes."


def tap(db, bars, kind, outcome):
    db.execute("CREATE TABLE IF NOT EXISTS notice_feedback(id INTEGER PRIMARY KEY, ts REAL NOT NULL, "
               "notification_id INTEGER, kind TEXT NOT NULL, outcome TEXT NOT NULL)")
    db.execute("INSERT INTO notice_feedback(ts, notification_id, kind, outcome) VALUES(?,?,?,?)", (1.0, None, kind, outcome))
    return bars.record(kind, outcome)


def test_third_dismissal_in_a_row_raises_bar(db):
    now = [1000.0]
    bars = RisingBars(db, lambda: now[0])
    assert not tap(db, bars, "checkin", "dismissed")["raised"]
    assert not tap(db, bars, "checkin", "dismissed")["raised"]
    out = tap(db, bars, "checkin", "dismissed")
    assert out["raised"] and out["bar"] == BAR
    assert bars.blocks("checkin", VAGUE) and not bars.blocks("checkin", SPECIFIC)


def test_an_act_in_between_breaks_the_streak(db):
    bars = RisingBars(db)
    for o in ("dismissed", "dismissed", "acted", "dismissed"):
        assert not tap(db, bars, "checkin", o)["raised"]
    assert not bars.blocks("checkin", VAGUE)


def test_act_lifts_a_raised_bar(db):
    bars = RisingBars(db)
    for _ in range(3):
        tap(db, bars, "heads_up", "dismissed")
    assert bars.blocks("heads_up", VAGUE)
    assert tap(db, bars, "heads_up", "acted")["lifted"]
    assert not bars.blocks("heads_up", VAGUE) and bars.listing() == []


def test_kinds_are_separate(db):
    bars = RisingBars(db)
    for _ in range(3):
        tap(db, bars, "checkin", "dismissed")
    assert not bars.blocks("heads_up", VAGUE)


def test_bar_ends_after_a_week_and_a_fourth_dismissal_does_not_extend_it(db):
    now = [1000.0]
    bars = RisingBars(db, lambda: now[0])
    for _ in range(3):
        tap(db, bars, "checkin", "dismissed")
    now[0] += WEEK_S - 10
    assert not tap(db, bars, "checkin", "dismissed")["raised"]  # still inside the week: not renewed
    now[0] += 20
    assert not bars.blocks("checkin", VAGUE)
    assert tap(db, bars, "checkin", "dismissed")["raised"]  # a fresh streak of dismissals starts a new week


def test_given_score_beats_text(db):
    bars = RisingBars(db)
    for _ in range(3):
        tap(db, bars, "checkin", "dismissed")
    assert bars.blocks("checkin", SPECIFIC, 0.2) and not bars.blocks("checkin", VAGUE, 0.9)


def test_listing_names_the_reason_and_reset_lifts(db):
    bars = RisingBars(db, lambda: 1000.0)
    for _ in range(3):
        tap(db, bars, "checkin", "dismissed")
    row = bars.listing()[0]
    assert row["name"] == "Check-ins" and row["days_left"] == 7 and "3 in a row" in row["reason"]
    assert bars.reset("checkin") and not bars.reset("checkin") and bars.listing() == []


def test_notifier_records_but_does_not_speak_a_line_under_the_bar(db):
    clock = Clock("America/Chicago")
    clock.freeze(__import__("datetime").datetime(2026, 12, 15, 14, 0, tzinfo=clock.now().tzinfo))

    async def speak(text, room=None):
        return True

    n = Notifier(db, EventBus(), clock, speak)
    for _ in range(3):
        tap(db, n.bars, "checkin", "dismissed")

    async def go():
        low = await n.notify("checkin", VAGUE)
        high = await n.notify("checkin", SPECIFIC)
        urgent = await n.notify("checkin", VAGUE + " now", urgent=True)
        return low, high, urgent

    low, high, urgent = asyncio.run(go())
    assert low["cooled"] and not low["spoken"]
    assert not high.get("cooled")
    assert not urgent.get("cooled")
