""" "When is the call the bank task due" reads the one matching task, with no model call."""
from basil.cos.board import TaskBoard
from basil.events import EventBus
from tests.test_instant import make


async def test_when_is_a_task_due(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    inst.board = TaskBoard(db, EventBus(), lambda: clock.now().timestamp())

    async def say(said: str):  # type: ignore[no-untyped-def]
        return await inst.answer(said, person=True)

    await inst.board.add("Call the bank", due="2026-11-27")
    await inst.board.add("Mow")
    assert await say("when is the call the bank task due") == "Call the bank is due Friday, November 27."
    assert await say("when's my task to call the bank due") == "Call the bank is due Friday, November 27."
    assert await say("when is the mow task due") == "Mow has no due date."
    assert await say("when is the taxes task due") is None  # no such task
    assert await say("when is my next task due") is None
