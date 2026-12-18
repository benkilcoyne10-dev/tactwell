"""'Snooze' right after a reminder or alarm goes off."""
from datetime import timedelta

import pytest

from tests.test_instant import make


def rang(db, clock, reminders, text="Alarm", ago=1):  # type: ignore[no-untyped-def]
    row = reminders.add(text, clock.now() + timedelta(minutes=5))
    db.execute("UPDATE reminders SET status='fired', fired_at=? WHERE id=?",
               (clock.now().timestamp() - ago * 60, row["id"]))


@pytest.mark.parametrize("said,at", [("snooze", "10:10 AM"), ("snooze that for 20 minutes", "10:20 AM"),
                                     ("remind me again in an hour", "11:00 AM")])
async def test_snoozes_what_just_rang(db, clock, said, at) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, undo = make(db, clock)
    rang(db, clock, reminders, "call mom", ago=5)
    rang(db, clock, reminders, "Alarm", ago=1)
    assert await inst.answer(said, person=True) == f"Snoozed until {at}."
    assert [r["text"] for r in reminders.list()] == ["Alarm"]
    assert undo.records[-1][0] == "reminder_cancel"


async def test_nothing_recent_goes_to_the_model(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    rang(db, clock, reminders, ago=20)
    assert await inst.answer("snooze", person=True) is None
    assert reminders.list() == []


async def test_only_a_person_snoozes(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    rang(db, clock, reminders)
    assert await inst.answer("snooze", person=False) is None
    assert await inst.answer("snooze garage alerts for an hour", person=True) is None
