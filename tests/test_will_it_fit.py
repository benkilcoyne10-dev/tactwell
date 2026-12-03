"""Will it fit? Hours needed against free calendar hours before the deadline; silent when it fits."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from basil.clock import Clock
from basil.cos.willfit import WillItFit, first_squeeze, free_minutes, line
from tests.conftest import CHICAGO

NOW = datetime(2026, 11, 28, 18, 0, tzinfo=CHICAGO)  # Saturday 6 PM
MON = datetime(2026, 11, 30, 23, 0, tzinfo=CHICAGO)


def _busy(day: int, h0: int, h1: int, title: str = "busy") -> dict[str, Any]:
    return {"title": title, "start": f"2026-11-{day:02d}T{h0:02d}:00:00-06:00", "end": f"2026-11-{day:02d}T{h1:02d}:00:00-06:00"}


def test_free_minutes() -> None:
    # Saturday 6-9 PM = 3 h; Sunday 8-9 = 13 h; Monday 8-9 PM = 13 h: 29 h, less what's booked
    assert free_minutes(NOW, MON, []) == 29 * 60
    events = [_busy(29, 8, 21, "Moving boxes"), _busy(30, 8, 20, "Work")]
    assert free_minutes(NOW, MON, events) == 3 * 60 + 60  # Saturday evening and Monday 8-9 PM


def test_silent_when_it_fits_and_one_line_when_it_doesnt() -> None:
    outline = {"title": "ENGL outline", "minutes": 180, "due": MON, "key": "plan:engl"}
    assert first_squeeze([outline], NOW, []) is None  # plenty of room: nothing to say
    events = [_busy(28, 18, 21), _busy(29, 8, 21), _busy(30, 8, 19)]  # only Monday 7-9 PM is free
    squeeze = first_squeeze([outline], NOW, events)
    assert squeeze is not None and squeeze["free"] == 120
    assert line(squeeze, NOW) == "ENGL outline needs about 3 h; you have 2 free hours before Mon 11 PM."
    squeeze["free"] = 45
    assert line(squeeze, NOW).endswith("you have 45 free minutes before Mon 11 PM.")
    squeeze["free"] = 0
    assert line(squeeze, NOW).endswith("you have no free time before Mon 11 PM.")


def test_deadlines_add_up() -> None:
    quiz = {"title": "IPC quiz", "minutes": 60, "due": datetime(2026, 11, 29, 23, 0, tzinfo=CHICAGO), "key": "q"}
    outline = {"title": "ENGL outline", "minutes": 120, "due": MON, "key": "o"}
    events = [_busy(28, 18, 21), _busy(29, 8, 20), _busy(30, 8, 20)]  # an hour free Sunday, an hour Monday
    squeeze = first_squeeze([outline, quiz], NOW, events)
    assert squeeze["task"]["key"] == "o" and squeeze["needed"] == 180 and squeeze["free"] == 120
    assert line(squeeze, NOW) == "IPC quiz and ENGL outline need about 3 h together; you have 2 free hours before Mon 11 PM."


class Cal:
    name = "google"

    async def events(self, start: Any, end: Any) -> list[dict[str, Any]]:
        return [_busy(28, 18, 21), _busy(29, 8, 21), _busy(30, 8, 19)]


class Fresh:
    available = True

    def open_items(self) -> list[dict[str, Any]]:
        return [{"key": "engl", "title": "ENGL outline", "minutes": 180, "due": "2026-11-30"},
                {"key": "later", "title": "Far off", "minutes": 600, "due": "2027-02-01"}]


async def test_the_heads_up(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(NOW)
    items = await WillItFit(clock, Cal(), Fresh()).heads_up()
    assert len(items) == 1 and items[0]["kind"] == "fit" and items[0]["tone"] == "warn"
    assert items[0]["text"] == "ENGL outline needs about 3 h; you have 2 free hours before Mon 11 PM."

    class Demo(Cal):
        name = "fixture"

    assert await WillItFit(clock, Demo(), Fresh()).heads_up() == []


async def test_an_all_day_assignment_is_due_at_the_end_of_its_day() -> None:
    from datetime import datetime
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo

    from basil.cos.willfit import WillItFit

    async def plan(days: int):  # type: ignore[no-untyped-def]
        return {"items": [{"title": "Essay", "due": "2026-12-04T00:00:00-06:00", "all_day": True, "minutes": 60}]}

    coursework = SimpleNamespace(enabled=True, plan=plan)
    [task] = await WillItFit(None, coursework=coursework).tasks(datetime(2026, 12, 1, 9, 0, tzinfo=ZoneInfo("America/Chicago")))
    assert (task["due"].day, task["due"].hour, task["due"].minute) == (4, 23, 59)
