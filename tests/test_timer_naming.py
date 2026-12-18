"""Naming the running timer, with no model call."""
from basil.undo import UndoJournal
from tests.test_instant import make


async def test_name_a_running_timer(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)

    async def say(said: str):  # type: ignore[no-untyped-def]
        out = await inst.answer(said, person=True)
        return getattr(out, "text", out) if out is not None else None

    assert "No timers" in str(await say("call the timer pasta"))
    await say("set a timer for 5 minutes")
    assert "Pasta timer" in str(await say("call the timer pasta"))
    assert reminders.list()[0]["text"] == "Pasta timer"
    assert "Eggs timer" in str(await say("rename the pasta timer to eggs"))
    await say("set a timer for 9 minutes")
    assert "Which one" in str(await say("name the timer rice"))
    assert sorted(r["text"] for r in reminders.list()) == ["Eggs timer", "Timer"]


async def test_rename_undoes(db, clock) -> None:  # type: ignore[no-untyped-def]
    _, reminders, *_ = make(db, clock)
    row = reminders.add("Timer", "in 5 minutes", kind="timer")
    assert reminders.rename(row["id"], "Pasta timer")
    journal = UndoJournal(db, reminders=reminders)
    entry = await journal.record("reminder_rename", "rename", {"id": row["id"], "text": "Timer"}, source="voice")
    await journal.undo(entry["id"])
    assert reminders.get(row["id"])["text"] == "Timer"
