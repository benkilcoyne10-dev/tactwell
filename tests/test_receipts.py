"""Accountability with receipts: a number the user commits to, held with his yes, checked against the real count."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pytest

from basil.cos.receipts import Receipts, detect, receipt_line

SAT = date(2026, 11, 28)  # a Saturday


def test_only_checkable_commitments_are_caught() -> None:
    got = detect("I'll get 50 signatures by Sunday.", SAT)
    assert got == {"target": 50, "unit": "signatures", "mission": "school-board", "due": "2026-11-29",
                   "said": "I'll get 50 signatures by Sunday."}
    assert detect("4 training days this week", SAT)["mission"] == "strength"
    assert detect("3 paying clients by Dec 15", SAT)["due"] == "2026-12-15"
    assert detect("Knock 10 things off the move list by Monday", SAT)["mission"] == "maple-ave"
    assert detect("how many signatures by Sunday?", SAT) is None   # a question
    assert detect("maybe 50 signatures by Sunday", SAT) is None    # a hedge
    assert detect("I have 50 signatures", SAT) is None              # no deadline: not a commitment to check
    assert detect("I'll call Dana by Sunday", SAT) is None          # no number Basil can check


def test_the_receipt_says_what_happened_plainly() -> None:
    c = {"target": 50, "unit": "signatures", "due": "2026-11-29", "mission": "school-board", "baseline": 20}
    assert receipt_line(c, 52) == "Receipt: you said 50 signatures by Sunday. The count is 52: done, with 2 to spare. +32 since you said it."
    assert receipt_line(c, 34) == "Receipt: you said 50 signatures by Sunday. The count is 34, 16 short. +14 since you said it."
    assert "no real count" in receipt_line(c, None)
    week = {"target": 4, "unit": "training days", "due": "2026-11-29", "mission": "strength", "baseline": 2}
    assert receipt_line(week, 4) == "Receipt: you said 4 training days by Sunday. The count is 4: done."


class Missions:
    def __init__(self) -> None:
        self.values: dict[str, Any] = {"school-board": 20, "coaching": None}

    def board(self, include_inactive: bool = False) -> dict[str, Any]:
        return {"missions": [{"id": k, "value": v} for k, v in self.values.items()]}


class Clock:
    def __init__(self) -> None:
        self.at = datetime(2026, 11, 28, 15, 0)

    def now(self) -> datetime:
        return self.at


async def test_held_with_his_yes_then_reported_the_morning_after(db) -> None:  # type: ignore[no-untyped-def]
    said: list[str] = []

    async def notify(text: str) -> None:
        said.append(text)

    missions, clock = Missions(), Clock()
    r = Receipts(db, clock, missions, notify=notify)
    assert await r.observe("I'll get 3 paying clients by Friday", "chat") is None  # no real count behind it yet
    assert await r.observe("I'll get 50 signatures by Sunday", "scheduler") is None  # not the user's own words
    ask = await r.observe("I'll get 50 signatures by Sunday", "chat")
    assert ask is not None and ask["baseline"] == 20 and r.pending()[0]["id"] == ask["id"]
    held = await r.answer(ask["id"], True)
    assert held is not None and r.pending() == [] and r.board()[0]["now"] == 20
    missions.values["school-board"] = 34
    clock.at = datetime(2026, 11, 29, 21, 0)  # Sunday evening: the day isn't over
    assert await r.check() == []
    clock.at = datetime(2026, 11, 30, 7, 0)  # Monday before 8: still quiet
    assert await r.check() == []
    clock.at = datetime(2026, 11, 30, 8, 5)
    assert await r.check() == ["Receipt: you said 50 signatures by Sunday. The count is 34, 16 short. +14 since you said it."]
    assert said == ["Receipt: you said 50 signatures by Sunday. The count is 34, 16 short. +14 since you said it."]
    assert await r.check() == [] and r.board() == []  # reported once


async def test_no_means_never_asked_again(db) -> None:  # type: ignore[no-untyped-def]
    r = Receipts(db, Clock(), Missions())
    ask = await r.observe("50 signatures by Sunday", "chat")
    assert await r.answer(ask["id"], False) is None
    assert await r.observe("50 signatures by Sunday", "chat") is None
    with pytest.raises(KeyError):
        await r.answer("r-nope", True)


def test_list_items_count_only_what_was_checked_since() -> None:
    from basil.cos.receipts import receipt_line

    c = {"due": "2026-12-06", "target": 5, "unit": "list items", "baseline": 40, "mission": "maple-ave"}
    assert receipt_line(c, 40).endswith("0 checked off since you said it: 5 short.")
    assert receipt_line(c, 45).endswith("5 checked off since you said it: done.")


async def test_training_days_are_counted_over_the_week_that_ends_on_the_due_date(db) -> None:  # type: ignore[no-untyped-def]
    trained = ["2026-11-23", "2026-11-24", "2026-11-26", "2026-11-27"]  # Mon, Tue, Thu, Fri

    class Kpis:
        def _training_days(self, first: date, last: date) -> set[str]:
            return {d for d in trained if first.isoformat() <= d <= last.isoformat()}

    missions, clock = Missions(), Clock()
    missions.kpis, missions.values["strength"] = Kpis(), 3  # the rolling count the morning after has lost Monday
    r = Receipts(db, clock, missions)
    clock.at = datetime(2026, 11, 28, 15, 0)
    ask = await r.observe("4 training days this week", "chat")
    assert ask is not None and ask["due"] == "2026-11-29"
    await r.answer(ask["id"], True)
    clock.at = datetime(2026, 11, 30, 8, 5)
    assert await r.check() == ["Receipt: you said 4 training days by Sunday. The count is 4: done."]
