"""D15-7: with no time zone set, a daily 9 PM reminder still fires at 9 PM after a daylight saving change."""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from basil.clock import Clock
from basil.db import Database
from basil.events import EventBus
from basil.tools.reminders import ReminderService

CT = ZoneInfo("America/Chicago")


@pytest.fixture
def central_pc():  # type: ignore[no-untyped-def]
    if not hasattr(time, "tzset"):  # Windows: only its own zone, so this runs on a PC set to Central
        if any(datetime(2026, m, 1, 12).astimezone().utcoffset() != datetime(2026, m, 1, 12, tzinfo=CT).utcoffset()
               for m in (1, 7)):
            pytest.skip("needs a PC on Central time")
        yield
        return
    old = os.environ.get("TZ")
    os.environ["TZ"] = "America/Chicago"  # the PC's own clock; Basil's time zone setting is left empty
    time.tzset()
    yield
    if old is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = old
    time.tzset()


def _pc_now(moment: datetime) -> datetime:
    return datetime.fromtimestamp(moment.timestamp()).astimezone()  # as datetime.now().astimezone() gives it


@pytest.mark.parametrize("first", [datetime(2026, 10, 31, 21, 0, tzinfo=CT), datetime(2027, 3, 13, 21, 0, tzinfo=CT)])
async def test_daily_keeps_its_wall_time(central_pc, tmp_path, first) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("")
    clock.freeze(_pc_now(first - timedelta(hours=3)))
    db = Database(tmp_path / "t.db")
    svc = ReminderService(db, EventBus(), clock)
    rid = svc.add("Bedtime", _pc_now(first), repeat="daily")["id"]
    for _ in range(3):  # fires each night as the night comes
        due = db.one("SELECT due_at FROM reminders WHERE id=?", (rid,))["due_at"]
        clock.freeze(_pc_now(datetime.fromtimestamp(due + 1, tz=timezone.utc)))
        assert (await svc.check_due())
        nxt = db.one("SELECT due_at FROM reminders WHERE id=?", (rid,))["due_at"]
        assert datetime.fromtimestamp(nxt, tz=CT).strftime("%H:%M") == "21:00"
    db.close()
