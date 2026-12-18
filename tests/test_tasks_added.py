""" "What did I add to my task list today" is read from the task board, with no model call."""
from datetime import timedelta

from basil.cos.board import TaskBoard
from basil.events import EventBus
from tests.test_instant import make


async def test_tasks_added_today(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    inst.board = TaskBoard(db, EventBus(), lambda: clock.now().timestamp())

    async def say(said: str) -> str:
        return str(await inst.answer(said, person=True))

    assert await say("what did I add to my task list today") == "No tasks added today."
    await say("add a task to file the taxes")
    assert await say("what did I add to my task list today") == "1 added today: File the taxes."
    assert await say("what tasks did I add this week") == "1 added this week: File the taxes."
    assert await say("what tasks did I add yesterday") == "No tasks added yesterday."
    clock.freeze(clock.now() + timedelta(days=1))
    assert await say("what tasks did I add yesterday") == "1 added yesterday: File the taxes."
