"""With no time zone set (every new install), a date on the other side of a clock change keeps its hour: "April 10 at
9 AM" asked in December was kept as 9 AM winter time and rang at 10."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from basil.clock import Clock
from basil.db import Database
from basil.events import EventBus
from basil.tools.reminders import ReminderService
from test_d15_7_daily_across_dst import central_pc  # noqa: F401

CT = ZoneInfo("America/Chicago")


def _clock(moment: datetime) -> Clock:
    clock = Clock("")
    clock._offset = moment - datetime.now(timezone.utc)  # the real clock, moved: a frozen one keeps the zone it is given
    return clock


@pytest.mark.parametrize(("now", "said", "day"), [
    (datetime(2026, 12, 22, 9, tzinfo=CT), "april 10 at 9 am", "2027-04-10"),
    (datetime(2027, 3, 13, 12, tzinfo=CT), "tomorrow at 9 am", "2027-03-14"),
    (datetime(2027, 3, 13, 12, tzinfo=CT), "2027-03-14T09:00", "2027-03-14"),
    (datetime(2026, 10, 30, 12, tzinfo=CT), "monday at 9 am", "2026-11-02")])
def test_a_reminder_past_the_change_rings_at_the_hour_it_was_asked_for(central_pc, tmp_path, now, said, day) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    db = Database(tmp_path / "t.db")
    row = ReminderService(db, EventBus(), _clock(now)).add("File the taxes", said)
    assert datetime.fromtimestamp(row["due_at"], CT).strftime("%Y-%m-%d %H:%M") == f"{day} 09:00"
    assert row["due"].startswith(f"{day}T09:00")  # and is shown at that hour
    db.close()


def test_the_pc_zone_agrees_with_the_real_one(central_pc) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    zone = Clock("").now().tzinfo
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for hours in range(0, 366 * 24, 1):  # both changes, the hour that never comes and the one that comes twice
        moment = start + timedelta(hours=hours, minutes=30)
        here, there = moment.astimezone(zone), moment.astimezone(CT)
        assert here.replace(tzinfo=None) == there.replace(tzinfo=None) and here.utcoffset() == there.utcoffset()
        assert here.timestamp() == moment.timestamp()
    assert datetime(1950, 7, 4, 12, tzinfo=zone).utcoffset() is not None  # Windows can't tell; a date is still a date
    assert datetime(9999, 12, 31, 23, tzinfo=zone).isoformat().startswith("9999-12-31T23:00")
