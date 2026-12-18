"""The month's AI bill, ahead of time: one line only when a budget the user set will be passed at this pace."""

import json
from datetime import datetime

from basil.brain.governor import pace_heads_up, set_budget
from basil.db import Database


def test_one_line_only_when_the_pace_passes_a_budget(tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = Database(tmp_path / "b.db")
    db.set_setting("usage:2026-12-01", json.dumps({"m": {"purpose_cost": {"rewind": 4.0, "chat": 1.0}}}))
    ten = datetime(2026, 12, 10, 8, 0)
    assert pace_heads_up(db, ten) == []  # no budgets, no line
    set_budget(db, "rewind", 10)  # $4 in 10 days reaches $10 on the 25th
    set_budget(db, "chat", 20)  # never at this pace
    [card] = pace_heads_up(db, ten)
    assert "rewind passes its $10.00 budget on Dec 25" in card["text"]
    assert pace_heads_up(db, datetime(2026, 12, 4, 8, 0)) == []  # too early to pace
    set_budget(db, "rewind", 3)  # already passed: the Systems line covers that
    assert pace_heads_up(db, ten) == []
    db.close()
