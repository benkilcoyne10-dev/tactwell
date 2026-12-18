"""Every other day, every other week and monthly reminders."""
from datetime import datetime

import pytest

from basil.tools.reminders import next_repeat
from test_instant import make


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone()


@pytest.mark.parametrize("repeat, start, then", [
    ("alternate", "2026-12-14T09:00", (12, 16)),
    ("biweekly", "2026-12-25T09:00", (1, 8)),
    ("monthly", "2026-12-05T09:00", (1, 5)),
    ("monthly", "2027-01-28T09:00", (2, 28)),
])
def test_next_repeat(repeat, start, then):
    after = next_repeat(_at(start), repeat)
    assert (after.month, after.day, after.hour) == (*then, 9)


@pytest.mark.parametrize("said, repeat, reply", [  # the test clock is Thursday, November 26, 10 AM
    ("remind me every other day at 9 pm to water the plants", "alternate",
     "I'll remind you every other day at 9:00 PM, starting Thursday, November 26: Water the plants."),
    ("remind me to take out recycling every other friday at 8 am", "biweekly",
     "I'll remind you every other Friday at 8:00 AM, starting Friday, November 27: Take out recycling."),
    ("remind me on the first of every month at 9 am to pay rent", "monthly",
     "I'll remind you on the 1st of every month at 9:00 AM, starting Tuesday, December 1: Pay rent."),
])
async def test_said_out_loud(db, clock, said, repeat, reply):  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)
    assert await inst.answer(said, person=True) == reply
    assert [r["repeat"] for r in reminders.list()] == [repeat]


async def test_a_day_past_the_28th_is_not_set_in_code(db, clock):  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)
    assert await inst.answer("remind me on the 31st of every month at 9 am to pay rent", person=True) is None
    with pytest.raises(ValueError):
        reminders.add("Rent", "dec 31 at 9 am", repeat="monthly")


async def test_one_day_asked(db, clock):  # type: ignore[no-untyped-def]
    inst = make(db, clock)[0]
    await inst.answer("remind me every other day at 9 pm to water the plants", person=True)
    assert await inst.answer("any reminders tomorrow", person=True) == "No reminders tomorrow."
    assert "Water the plants" in await inst.answer("any reminders saturday", person=True)
