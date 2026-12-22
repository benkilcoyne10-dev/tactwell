"""'Set a reminder …' means 'remind me …'."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from basil.clock import Clock
from basil.cos.instant import _REMIND, Instant, _norm
from basil.db import Database
from basil.events import EventBus
from basil.tools.reminders import ReminderService, parse_when


@pytest.mark.parametrize("said,when", [
    ("set a reminder to call Mom at 5 pm", "at 5 pm"),
    ("set a reminder for 5 pm to call Mom", "at 5 pm"),
    ("create a reminder for tomorrow to call Mom", "tomorrow"),
    ("Basil, make a reminder in 20 minutes to call Mom", "in 20 minutes"),
    ("add a reminder for friday at 9 am to call Mom", "friday at 9 am"),
])
def test_same_as_remind_me(said: str, when: str) -> None:
    m = next(m for m in (r.match(_norm(said)) for r in _REMIND) if m)
    assert (m.group("what"), m.group("when").lower()) == ("call Mom", when)


@pytest.mark.parametrize("said", ["set a reminder", "set a reminder for Mom's birthday", "set a reminder to call Mom"])
def test_no_time_goes_to_the_model(said: str) -> None:
    assert not any(r.match(_norm(said)) for r in _REMIND)


@pytest.mark.parametrize("said, hour, day", [("monday at 9 sharp", 9, 14), ("lunchtime tomorrow", 12, 13),
                                             ("tomorrow at lunch", 12, 13), ("noon sharp tomorrow", 12, 13)])
def test_sharp_and_lunchtime_are_understood(said: str, hour: int, day: int) -> None:
    saturday = datetime(2026, 12, 12, 16, 30, tzinfo=timezone(timedelta(hours=-6)))
    moment = parse_when(said, saturday)
    assert (moment.day, moment.hour, moment.minute) == (day, hour, 0)



async def _asked(tmp_path, said: str) -> "tuple[str | None, list[tuple[str, str, str]]]":  # type: ignore[no-untyped-def]
    """The answer without a model, and what was set: (text, local day and time, repeat). It is Tue Dec 22 2026, 7 AM."""
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 22, 7, 0, tzinfo=ZoneInfo("America/Chicago")))
    db = Database(tmp_path / "t.db")
    reminders = ReminderService(db, EventBus(), clock)
    answer = await Instant(clock, db=db, reminders=reminders).answer(said, True)
    rows = [(r["text"], r["due"][:16], r["repeat"]) for r in reminders.list()]
    db.close()
    return answer, rows


@pytest.mark.parametrize("said, text, due, repeat", [
    ("remind me to file the taxes on april 10 at 9 am", "File the taxes", "2027-04-10T09:00", ""),
    ("remind me to call the bank april 10th at 9 am", "Call the bank", "2027-04-10T09:00", ""),
    ("remind me to pay rent on the 1st at 9 am", "Pay rent", "2027-01-01T09:00", ""),
    ("remind me to call Mom on christmas at 10 am", "Call Mom", "2026-12-25T10:00", ""),
    ("remind me to call Mom on 12/28 at 10 am", "Call Mom", "2026-12-28T10:00", ""),
    ("remind me to call Mom at 5 pm", "Call Mom", "2026-12-22T17:00", ""),
    ("remind me to call Mom next monday at 10 am", "Call Mom", "2026-12-28T10:00", ""),
    ("remind me to take my pills every morning at 8", "Take my pills", "2026-12-22T08:00", "daily"),
    ("remind me every night at 9:30 to lock up", "Lock up", "2026-12-22T21:30", "daily")])
async def test_the_day_said_before_the_time_is_the_day_it_rings(tmp_path, said, text, due, repeat) -> None:  # type: ignore[no-untyped-def]
    answer, rows = await _asked(tmp_path, said)
    assert rows == [(text, due, repeat)] and text in str(answer)


@pytest.mark.parametrize("said", [
    "remind me to call the dentist next week at 10 am", "remind me to call Mom this weekend at 10 am",
    "remind me to call Mom on her birthday at 10 am", "remind me to stretch every hour at noon",
    "remind me to renew it on april 10 2028 at 9 am", "remind me to buy tickets for may 5 at 9 am"])
async def test_a_day_it_cannot_read_is_never_taken_as_today(tmp_path, said) -> None:  # type: ignore[no-untyped-def]
    assert await _asked(tmp_path, said) == (None, [])  # the model reads it, or asks


async def test_the_example_given_when_a_reminder_failed_works(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from basil.brain.local_engine import NOT_SET

    said = NOT_SET.split('"')[1]
    assert (await _asked(tmp_path, said))[1] == [("Take my pills", "2026-12-22T09:00", "daily")]
