"""The shared daily budget: five unasked lines a day, the rest wait for tomorrow's digest."""
from __future__ import annotations

import asyncio

from basil.clock import Clock
from basil.cos.checkins import Notifier
from basil.cos.daybudget import DayBudget, rank
from basil.events import EventBus


def six():
    return [{"text": f"line {i}", "score": s} for i, s in enumerate([0.2, 0.9, 0.5, 0.7, 0.1, 0.6])]


def test_rank_keeps_five_best_and_holds_lowest():
    keep, wait = rank(six(), 5)
    assert [c["text"] for c in wait] == ["line 4"]
    assert len(keep) == 5


def test_rank_ties_keep_arrival_order():
    keep, wait = rank([{"text": "a"}, {"text": "b"}, {"text": "c"}], 2)
    assert [c["text"] for c in keep] == ["a", "b"] and [c["text"] for c in wait] == ["c"]


def test_admit_caps_and_holds_for_digest(db):
    b = DayBudget(db, lambda: "2026-12-15")
    assert [b.admit("heads_up", f"t{i}", 0.5) for i in range(6)] == [True] * 5 + [False]
    assert [h["text"] for h in b.waiting()] == ["t5"]
    assert b.take_waiting()[0]["text"] == "t5" and b.waiting() == []


def test_new_day_resets_count(db):
    day = ["2026-12-15"]
    b = DayBudget(db, lambda: day[0])
    for i in range(5):
        b.admit("checkin", f"t{i}")
    assert b.admit("checkin", "extra") is False
    day[0] = "2026-12-16"
    assert b.admit("checkin", "fresh") is True


def test_cap_setting_and_briefing_never_counted(db):
    db.set_setting("notify.daily_cap", "1")
    b = DayBudget(db, lambda: "d")
    assert b.admit("heads_up", "one") and not b.admit("heads_up", "two")
    assert all(b.admit("briefing", f"b{i}") for i in range(4))


def test_duplicate_held_line_kept_once(db):
    b = DayBudget(db, lambda: "d")
    db.set_setting("notify.daily_cap", "0")
    b.admit("scout", "same", 0.3)
    b.admit("scout", "same", 0.3)
    assert len(b.waiting()) == 1


def test_notifier_holds_sixth_unasked_line(db):
    clock = Clock("America/Chicago")
    clock.freeze(__import__("datetime").datetime(2026, 12, 15, 14, 0, tzinfo=clock.now().tzinfo))
    said: list[str] = []

    async def speak(text, room=None):
        said.append(text)
        return True

    n = Notifier(db, EventBus(), clock, speak)

    async def run():
        out = []
        for i in range(6):
            out.append(await n.notify("heads_up", f"Cooper's flight moved to gate {i + 10}", speak=True))
        urgent = await n.notify("heads_up", "Smoke in the garage", urgent=True)
        mine = await n.notify("reminder", "Call the dentist at four")
        return out, urgent, mine

    out, urgent, mine = asyncio.run(run())
    assert [bool(o.get("over_budget")) for o in out] == [False] * 5 + [True]
    assert not out[5]["spoken"] and len(said) >= 5 and "gate 15" not in " ".join(said)
    assert not urgent.get("over_budget") and not mine.get("over_budget")
    assert n.daybudget.waiting()[0]["text"].endswith("gate 15")
