from datetime import timedelta
from typing import Any

from basil.cos.board import OpenLoops, TaskBoard
from basil.cos.endofday import EndOfDay
from basil.tools.reminders import ReminderService


class Calendar:
    def __init__(self, name: str, events: list[dict[str, Any]]) -> None:
        self.name, self.rows = name, events

    async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
        if self.rows is None:
            raise OSError("offline")
        return self.rows


async def test_what_got_done_and_what_is_first(db, bus, clock) -> None:
    board, loops = TaskBoard(db), OpenLoops(db)
    reminders = ReminderService(db, bus, clock)
    tomorrow = (clock.now() + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    day = EndOfDay(db, clock, reminders, Calendar("google", [
        {"title": "Lift", "start": tomorrow.replace(hour=14).isoformat(), "all_day": False},
        {"title": "Holiday", "start": tomorrow.date().isoformat(), "all_day": True},
        {"title": "Closing call", "start": tomorrow.isoformat(), "all_day": False}]))
    await board.add("Send quotes", state="done")
    await board.add("Still open")
    await loops.close((await loops.add("Call Pat back"))["id"])
    await loops.add("Papers to the clerk", due=tomorrow.date().isoformat())
    reminders.add("Trash out", tomorrow.replace(hour=7))
    said, tag = await day.instant("Shut down my day.", True)
    assert tag == "end_of_day"
    assert "Done today: Send quotes; Call Pat back." in said and "Still open" not in said
    assert "First tomorrow: Closing call at 9 AM. Also reminder at 7 AM: Trash out" in said
    assert "due: Papers to the clerk" in said


async def test_empty_day_demo_calendar_and_a_calendar_that_fails(db, bus, clock) -> None:
    TaskBoard(db), ReminderService(db, bus, clock)
    demo = EndOfDay(db, clock, google=Calendar("fixture", [{"title": "Fake", "start": clock.now().isoformat()}]))
    said = await demo.spoken()
    assert said == "Nothing marked done today. Nothing timed or due tomorrow in my records."
    assert "didn't answer" in await EndOfDay(db, clock, google=Calendar("google", None)).spoken()
    assert await demo.instant("end of day", False) is None
    assert await demo.instant("shut down the computer", True) is None


async def test_after_midnight_it_is_still_that_day() -> None:
    from datetime import date, datetime
    from types import SimpleNamespace

    from basil.cos.endofday import EndOfDay

    asked: list[date] = []

    async def first(day: date) -> list[str]:
        asked.append(day)
        return []

    clock = SimpleNamespace(now=lambda: datetime(2026, 12, 1, 0, 20))
    stub = SimpleNamespace(clock=clock, done=lambda day: asked.append(day) or [], first=first)
    await EndOfDay.spoken(stub)  # type: ignore[arg-type]
    assert asked == [date(2026, 11, 30), date(2026, 12, 1)]
