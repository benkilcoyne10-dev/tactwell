""""What do I have on my to do list" and "do I have anything due today" are the task board's, by rule."""
from __future__ import annotations

from tests.test_instant_task_asks import make


async def test_what_do_i_have_on_my_list(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, board = make(db, clock)
    await board.add("Fix the gate latch")
    for said in ("what do I have on my to do list", "what do I still have on my task list"):
        assert await inst.answer(said, person=True) == "1 task: Fix the gate latch.", said


async def test_do_i_have_anything_due_today(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, board = make(db, clock)
    await board.add("Return the library books", due=clock.now().date().isoformat())
    said = await inst.answer("do I have anything due today", person=True)
    assert said is not None and "Return the library books" in said, said


async def test_other_lists_stay_with_the_model(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, _ = make(db, clock)
    assert await inst.answer("what do I have on my calendar", person=True) is None
    assert await inst.answer("do I have anything due at the library", person=True) is None
