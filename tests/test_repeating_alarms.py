"""Repeating alarms are set in code, so they work with no model and no internet."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said,repeat,hour", [
    ("wake me at 7 every weekday", "weekdays", 7),
    ("wake me up at 6:30 am on weekdays", "weekdays", 6),
    ("set an alarm for 7 am every day", "daily", 7),
    ("set a daily alarm for 9 pm", "daily", 21),
    ("set a weekday alarm for 6 am", "weekdays", 6),
])
async def test_repeating_alarm(db, clock, said, repeat, hour) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)
    assert "Alarm set for" in await inst.answer(said, True)
    [row] = reminders.list()
    assert row["repeat"] == repeat and row["due"][11:13] == f"{hour:02d}"
    assert ("every weekday" if repeat == "weekdays" else "every day") in await inst.answer("what alarms do i have", True)


async def test_no_am_or_pm_is_left_to_the_model(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)
    assert await inst.answer("set an alarm for 7 every weekday", True) is None
    assert await inst.answer("set an alarm for 7 am every weekday", person=False) is None
    assert reminders.list() == []


async def test_turning_off_a_ringing_repeat_keeps_it(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)
    await inst.answer("set an alarm for 7 am every weekday", True)
    db.execute("UPDATE reminders SET fired_at=?", (clock.now().timestamp() - 30,))
    assert "stays" in await inst.answer("turn off the alarm", True)
    assert len(reminders.list()) == 1
    # asked by time, or later on, it's the whole alarm
    assert await inst.answer("cancel my 7 am alarm", True) == "Alarm cancelled."
    assert reminders.list() == []


async def test_one_day_a_week(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)  # the clock is on Thursday, November 26
    said = await inst.answer("wake me at 7 every Monday", True)
    assert said.startswith("Alarm set for 7:00 AM every Monday")
    [row] = reminders.list()
    assert row["repeat"] == "weekly" and row["due"].startswith("2026-11-30T07:00")
    assert await inst.answer("what alarms do i have", True) == "Alarm: 7:00 AM every Monday."


async def test_skip_one_ring_keeps_the_repeat(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)  # Thursday, November 26
    await inst.answer("set an alarm for 7 am every weekday", True)
    before = reminders.list()[0]["due"]
    said = await inst.answer("skip my next alarm", True)
    assert said.startswith("Skipping the 7:00 AM alarm") and "rings next" in said
    [row] = reminders.list()
    assert row["repeat"] == "weekdays" and row["due"] > before


async def test_skip_tomorrow_and_one_offs(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)
    assert await inst.answer("skip tomorrow's alarm", True) is None  # nothing to skip: the model says so
    await inst.answer("set an alarm for 7 am tomorrow", True)
    await inst.answer("set an alarm for 8 am tomorrow", True)
    assert await inst.answer("skip tomorrow's alarm", True) is None  # two fit: which one?
    assert await inst.answer("don't wake me tomorrow", person=False) is None
    assert (await inst.answer("don't wake me up tomorrow", True)).count("Skipping") == 2
    assert reminders.list() == []


@pytest.mark.parametrize("said,due", [  # said on Thursday, November 26, at 10 AM
    ("wake me at 7", "2026-11-27T07:00"),
    ("wake me up at 6:30 tomorrow", "2026-11-27T06:30"),
    ("wake me at 7 am saturday", "2026-11-28T07:00"),
    ("set an alarm for 7 am on monday", "2026-11-30T07:00"),
    ("set an alarm in 20 minutes", "2026-11-26T10:20"),
])
async def test_one_off_wake_ups(db, clock, said, due) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)
    assert "Alarm set for" in await inst.answer(said, True)
    [row] = reminders.list()
    assert row["due"].startswith(due) and not row["repeat"]


async def test_an_unclear_hour_is_left_to_the_model(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)
    for said in ("wake me at 12", "wake me at 2", "wake me at 7 tonight", "set an alarm for 7"):
        assert await inst.answer(said, True) is None
    assert reminders.list() == []
