"""Task asks: the "to" after "add a task" isn't part of the title, and "what tasks do I have" is answered."""
from __future__ import annotations

from basil.cos.board import TaskBoard
from basil.cos.instant import Instant
from basil.events import EventBus
from basil.tools.reminders import ReminderService
from tests.test_instant import Undo


def make(db, clock):  # type: ignore[no-untyped-def]
    board = TaskBoard(db, EventBus())
    return Instant(clock, db, ReminderService(db, EventBus(), clock), board, None, Undo(), mode_fn=lambda: "live"), board


async def test_to_is_not_part_of_the_title(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, board = make(db, clock)
    assert await inst.answer("add a task to email the landlord", person=True) == "Added to your tasks: Email the landlord."
    assert await inst.answer("new task tomatoes for Sam", person=True) == "Added to your tasks: Tomatoes for Sam."
    assert sorted(t["title"] for t in board.list()) == ["Email the landlord", "Tomatoes for Sam"]


async def test_what_tasks_do_i_have(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, board = make(db, clock)
    await board.add("Call mom")
    for said in ("what tasks do I have", "how many tasks do I have", "which to-dos do I have"):
        assert await inst.answer(said, person=True) == "1 task: Call mom.", said
