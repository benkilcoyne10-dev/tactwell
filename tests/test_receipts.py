"""Accountability with receipts: a number the user commits to, held with his yes, checked against the real count."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pytest

from basil.cos.receipts import Receipts, detect, receipt_line

SAT = date(2026, 11, 28)  # a Saturday




def test_the_receipt_says_what_happened_plainly() -> None:
    c = {"target": 50, "unit": "signatures", "due": "2026-11-29", "mission": "garden-club", "baseline": 20}
    assert receipt_line(c, 52) == "Receipt: you said 50 signatures by Sunday. The count is 52: done, with 2 to spare. +32 since you said it."
    assert receipt_line(c, 34) == "Receipt: you said 50 signatures by Sunday. The count is 34, 16 short. +14 since you said it."
    assert "no real count" in receipt_line(c, None)
    week = {"target": 4, "unit": "training days", "due": "2026-11-29", "mission": "strength", "baseline": 2}
    assert receipt_line(week, 4) == "Receipt: you said 4 training days by Sunday. The count is 4: done."


class Missions:
    def __init__(self) -> None:
        self.values: dict[str, Any] = {"garden-club": 20, "coaching": None}

    def board(self, include_inactive: bool = False) -> dict[str, Any]:
        return {"missions": [{"id": k, "value": v} for k, v in self.values.items()]}


class Clock:
    def __init__(self) -> None:
        self.at = datetime(2026, 11, 28, 15, 0)

    def now(self) -> datetime:
        return self.at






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
