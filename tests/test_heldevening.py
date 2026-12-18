"""Held nudges as one evening line: said once, only if worth it, an empty day is silent."""
from __future__ import annotations

import asyncio
import datetime as dt
from types import SimpleNamespace

from basil.clock import Clock
from basil.cos.checkins import CheckinService, Notifier
from basil.cos.heldevening import compose, due
from basil.events import EventBus

TODAY = "2026-12-15"


def held(*texts, day=TODAY, score=0.5):
    return [{"day": day, "kind": "heads_up", "text": t, "score": score} for t in texts]


def test_compose_empty_day_is_silent():
    assert compose([], TODAY) is None
    assert compose(held("Nothing much going on", "Keep it up"), TODAY) is None  # names nothing specific


def test_compose_names_what_waited_best_first():
    items = held("Cooper's flight moved to gate 15.", score=0.4) + held("Rent is due Friday, Dec 18.", score=0.8)
    assert compose(items, TODAY) == "Two things waited today: Rent is due Friday, Dec 18; Cooper's flight moved to gate 15."


def test_compose_caps_at_three_and_counts_the_rest():
    items = held(*[f"Package {i} arrives Dec {10 + i}" for i in range(5)])
    line = compose(items, TODAY)
    assert line.startswith("Three things waited today:") and line.endswith("And 2 more in the console.")


def test_compose_drops_older_days_and_duplicates():
    items = held("Order 4411 ships Dec 20", day="2026-12-14") + held("Order 4411 ships Dec 20") + held("order 4411 ships dec 20")
    assert compose(items, TODAY) == "One thing waited today: Order 4411 ships Dec 20."


def test_due_from_the_evening_hour_once():
    assert not due("18:59", "", TODAY) and due("19:00", "", TODAY) and not due("19:30", TODAY, TODAY)


def service(db, hour):
    clock = Clock("America/Chicago")
    clock.freeze(dt.datetime(2026, 12, 15, hour, 5, tzinfo=clock.now().tzinfo))
    said: list[str] = []

    async def speak(text, room=None):
        said.append(text)
        return True

    notifier = Notifier(db, EventBus(), clock, speak)
    svc = CheckinService(db, EventBus(), clock, notifier, SimpleNamespace(), SimpleNamespace())
    return svc, notifier, said


def test_service_reads_held_lines_once_and_clears_them(db):
    svc, n, said = service(db, 19)
    db.set_setting("notify.daily_cap", "0")
    n.daybudget.admit("heads_up", "Cooper's flight moved to gate 15", 0.7)
    n.daybudget.admit("scout", "Nothing to report", 0.3)
    db.set_setting("notify.daily_cap", "5")
    first = asyncio.run(svc.evening_held())
    assert first and first["text"] == "One thing waited today: Cooper's flight moved to gate 15." and said == [first["text"]]
    assert n.daybudget.waiting() == [] and asyncio.run(svc.evening_held()) is None and len(said) == 1


def test_service_empty_day_and_before_evening_say_nothing(db):
    svc, n, said = service(db, 19)
    assert asyncio.run(svc.evening_held()) is None and said == []
    early, n2, said2 = service(db, 15)
    db.set_setting("notify.daily_cap", "0")
    n2.daybudget.admit("heads_up", "Cooper's flight moved to gate 15", 0.7)
    assert asyncio.run(early.evening_held()) is None and said2 == [] and n2.daybudget.waiting()


def test_the_evening_line_is_not_counted_against_the_budget(db):
    svc, n, _ = service(db, 20)
    db.set_setting("notify.daily_cap", "0")
    n.daybudget.admit("heads_up", "Cooper's flight moved to gate 15", 0.7)
    out = asyncio.run(svc.evening_held())
    assert out and not out.get("over_budget") and n.daybudget.sent_today() == []
