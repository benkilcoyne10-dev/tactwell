"""The one thing: the single most important move across missions, by voice and on Today, with a 25-minute focus
start that only the user can begin."""
from __future__ import annotations

from typing import Any

import pytest

from basil.cos.onething import OneThing


class Missions:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    def board(self) -> dict[str, Any]:
        return {"missions": self.rows}


BOARD = [
    {"id": "done", "name": "Old", "status": "done", "next_move": {"move": "x", "why": ""}},
    {"id": "school-board", "name": "School board seat", "status": "at_risk", "status_label": "At risk",
     "next_move": {"move": "Get the signature range from the district clerk.", "why": "papers start Dec 1"}},
    {"id": "coaching", "name": "Coaching", "status": "behind", "next_move": {"move": "Write the one-pager", "why": ""}},
]


class Focus:
    def __init__(self) -> None:
        self.started: list[tuple[int, str]] = []

    async def start(self, minutes: int = 45, label: str = "") -> dict[str, Any]:
        self.started.append((minutes, label))
        return {"active": True, "label": label, "minutes_left": minutes}

    def status(self) -> dict[str, Any]:
        return {"active": bool(self.started), "label": self.started[-1][1] if self.started else ""}


async def test_the_one_thing_by_voice_and_its_focus_start() -> None:
    f = Focus()
    one = OneThing(Missions(BOARD), f)
    said = await one.answer("Basil, what's the one thing?")
    assert said == ("The one thing: Get the signature range from the district clerk, for School board seat. Why: "
                    "papers start Dec 1. Say \"start the one thing\" for a 25-minute focus block.")
    assert await one.answer("what's the most important thing right now") == said
    assert await one.answer("start the one thing", person=False) is None and f.started == []  # never in the background
    started = await one.answer("start the one thing", person=True)
    assert started == "Focus: Get the signature range from the district clerk, for 25 minutes. Everything else waits."
    assert f.started == [(25, "Get the signature range from the district clerk.")]
    assert one.card()["focus"]["active"] is True and one.card()["one"]["mission_id"] == "school-board"
    assert await one.answer("one thing at a time please") is None and await one.answer("what's next?") is None


async def test_nothing_to_name_is_said_plainly() -> None:
    one = OneThing(Missions([BOARD[0]]), Focus())
    assert one.pick() is None
    assert (await one.answer("what's the one thing")).startswith("No mission has a next move")
    with pytest.raises(LookupError):
        await one.start()
    with pytest.raises(PermissionError):
        await OneThing(Missions(BOARD), Focus()).start(person=False)
