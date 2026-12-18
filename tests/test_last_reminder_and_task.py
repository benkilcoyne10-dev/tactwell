"""'Move my last reminder' and 'delete my last task' are answered in code."""
from basil.cos.board import TaskBoard
from basil.cos.instant import Instant
from basil.events import EventBus
from basil.tools.reminders import ReminderService
from basil.undo import UndoJournal


def make(db, clock):  # type: ignore[no-untyped-def]
    reminders, board = ReminderService(db, EventBus(), clock), TaskBoard(db, EventBus())
    undo = UndoJournal(db, reminders=reminders)
    undo.board = board
    return (Instant(clock, db, reminders, board, None, undo, mode_fn=lambda: "live"),)


async def test_moves_the_newest_reminder_never_an_alarm(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer("move my last reminder to tomorrow", person=True) is None
    for said in ("remind me to call mom in 3 hours", "remind me to stretch in 1 hour", "set an alarm for 7 am"):
        assert await inst.answer(said, person=True)
    said = await inst.answer("move my last reminder to tomorrow", person=True)
    assert said.startswith("Moved.") and said.endswith(": Stretch.") and "tomorrow" in said


async def test_last_task_done_or_set_aside_with_undo(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer("delete my last task", person=True) is None
    for said in ("add rake leaves to my tasks", "add call the dentist to my tasks"):
        assert await inst.answer(said, person=True)
    assert await inst.answer("delete my last task", person=True) == "Took off your list: Call the dentist."
    last = db.query("SELECT id FROM undo_journal ORDER BY id DESC LIMIT 1")[0]["id"]
    assert "back on your list" in str(await inst.undo.undo(last))
    assert await inst.answer("mark the last task done", person=True) == "Marked done: Call the dentist."
    assert await inst.answer("check off my last task", person=True) == "Marked done: Rake leaves."


async def test_last_added_and_last_finished(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst = make(db, clock)[0]
    assert await inst.answer("what did I finish last", person=True) == "No finished tasks yet."
    for said in ("add rake leaves to my tasks", "add call the dentist to my tasks"):
        assert await inst.answer(said, person=True)
    assert await inst.answer("what was the last task I added", person=True) == "Call the dentist."
    assert await inst.answer("mark the last task done", person=True)
    assert await inst.answer("what was the last thing I finished", person=True) == "Call the dentist."


async def test_oldest_task_and_how_many_alarms(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.power import ASKED_DISK

    inst = make(db, clock)[0]
    for said in ("add rake leaves to my tasks", "add call the dentist to my tasks"):
        assert await inst.answer(said, person=True)
    assert await inst.answer("what's my oldest task", person=True) == "Rake leaves."
    assert await inst.answer("how many alarms are set", person=True) == "No alarms set."
    for at in ("5 am", "6 am", "7 am", "8 am"):
        assert await inst.answer(f"set an alarm for {at}", person=True)
    assert (await inst.answer("how many alarms do I have", person=True)).startswith("4 alarms, the next three: ")
    assert ASKED_DISK.match("how much storage is left")
