"""Going back to 0.1.6 and forward again: a reminder set here to repeat in a way 0.1.6 doesn't know.

0.1.6 knows daily, weekdays and weekly. A weekends, every-other-day, every-two-weeks or monthly reminder made on
this version rings once there and is marked fired. The rows below are what 0.1.6's check_due leaves; the next start
of this version must put each one back on its schedule and leave everything else as it was.
"""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from basil.clock import Clock
from basil.db import Database
from basil.events import EventBus
from basil.tools.reminders import ReminderService, next_repeat

ZONE = timezone(timedelta(hours=-7))  # a fixed zone: no tz database needed
NOW = datetime(2026, 12, 9, 9, 0, tzinfo=ZONE)  # a Wednesday
RANG = datetime(2026, 12, 2, 12, 0, tzinfo=ZONE)  # when 0.1.6 rang them


def _clock() -> Clock:
    clock = Clock()
    clock.freeze(NOW)
    return clock


class RepeatsAfterGoingBack(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "basil.db")
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.db.close)
        self.first_due: dict[int, float] = {}

    def row(self, text: str, repeat: str, status: str, due: datetime) -> int:
        cur = self.db.execute(
            "INSERT INTO reminders(kind, text, due_at, repeat, room, status, created_at, fired_at) "
            "VALUES('reminder', ?, ?, ?, NULL, ?, ?, ?)",
            (text, due.timestamp(), repeat, status, due.timestamp() - 3600,
             RANG.timestamp() if status == "fired" else None))
        self.first_due[int(cur.lastrowid)] = due.timestamp()
        return int(cur.lastrowid)

    def status(self, rid: int) -> tuple[str, datetime]:
        r = self.db.one("SELECT status, due_at FROM reminders WHERE id=?", (rid,))
        assert r is not None
        return r["status"], datetime.fromtimestamp(r["due_at"], tz=ZONE)

    def test_each_kind_older_versions_close_comes_back_on_schedule(self) -> None:
        sat = datetime(2026, 12, 5, 10, 0, tzinfo=ZONE)
        ids = {
            "monthly": self.row("Pay the shelf invoice", "monthly", "fired", RANG),
            "biweekly": self.row("Deep clean the gym mats", "biweekly", "fired", RANG),
            "alternate": self.row("Stretch the hamstrings", "alternate", "fired", RANG),
            "weekends": self.row("Long walk", "weekends", "fired", sat),
        }
        ReminderService(self.db, EventBus(), _clock())
        period = {"monthly": 31, "biweekly": 14, "alternate": 2, "weekends": 6}
        for kind, rid in ids.items():
            status, due = self.status(rid)
            self.assertEqual(status, "pending", kind)
            # the next time on its own schedule (the app's next_repeat, as its reminder loop would have moved it)
            nxt = next_repeat(datetime.fromtimestamp(self.first_due[rid], tz=ZONE), kind)
            while nxt is not None and nxt <= NOW:
                nxt = next_repeat(nxt, kind)
            self.assertEqual(due, nxt, kind)
            self.assertTrue(NOW < due <= NOW + timedelta(days=period[kind]), kind)

    def test_one_offs_cancelled_and_known_repeats_are_left_alone(self) -> None:
        one_off = self.row("Call about the brackets", "", "fired", RANG)
        cancelled = self.row("Old monthly", "monthly", "cancelled", RANG)
        daily = self.row("Compost", "daily", "pending", NOW + timedelta(hours=10))
        before = self.db.query("SELECT * FROM reminders ORDER BY id")
        service = ReminderService(self.db, EventBus(), _clock())
        self.assertEqual(self.db.query("SELECT * FROM reminders ORDER BY id"), before)
        self.assertEqual(service.revive_repeats(), [])
        self.assertEqual(self.status(one_off)[0], "fired")
        self.assertEqual(self.status(cancelled)[0], "cancelled")
        self.assertEqual(self.status(daily)[0], "pending")

    def test_a_second_start_changes_nothing(self) -> None:
        rid = self.row("Pay the shelf invoice", "monthly", "fired", RANG)
        ReminderService(self.db, EventBus(), _clock())
        first = self.status(rid)
        ReminderService(self.db, EventBus(), _clock())
        self.assertEqual(self.status(rid), first)


if __name__ == "__main__":
    unittest.main()
