"""Hardening, Dec 22: a clock that was wrong and is right again, the hour a clock change skips or repeats, February 29."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from basil.backup import Backups, recover_database
from basil.clock import Clock
from basil.cos.callnotes import due_from
from basil.cos.promises import due_date
from basil.db import Database
from basil.events import EventBus
from basil.repeats import past_date
from basil.tools.reminders import ReminderService, parse_when
from basil.updates import DAY_S, Updater

CT = ZoneInfo("America/Chicago")


def _service(db: Database, now: datetime) -> tuple[ReminderService, Clock]:
    clock = Clock("America/Chicago")
    clock.freeze(now)
    return ReminderService(db, EventBus(), clock), clock


def _due(db: Database, rid: int) -> datetime:
    return datetime.fromtimestamp(db.one("SELECT due_at FROM reminders WHERE id=?", (rid,))["due_at"], tz=CT)  # type: ignore[index]


@pytest.mark.parametrize("repeat, first, then", [
    ("daily", "2026-12-22 21:00", "2026-12-22 21:00"), ("weekly", "2026-12-24 21:00", "2026-12-24 21:00"),
    ("biweekly", "2026-12-30 21:00", "2026-12-30 21:00"), ("alternate", "2026-12-23 21:00", "2026-12-23 21:00"),
    ("weekdays", "2026-12-22 21:00", "2026-12-22 21:00"), ("weekends", "2026-12-26 21:00", "2026-12-26 21:00"),
    ("monthly", "2027-01-05 21:00", "2027-01-05 21:00"), ("", "2027-01-05 21:00", "2027-01-05 21:00")])
async def test_reminders_come_back_after_the_clock_was_years_ahead(db, repeat, first, then) -> None:  # type: ignore[no-untyped-def]
    now = datetime(2026, 12, 22, 15, 0, tzinfo=CT)
    svc, clock = _service(db, now)
    rid = svc.add("Pills", datetime.fromisoformat(first).replace(tzinfo=CT), repeat=repeat)["id"]
    await svc.check_due()
    clock.freeze(datetime(2031, 6, 3, 12, 0, tzinfo=CT))  # a flat battery, or someone moved it for a game
    await svc.check_due()
    assert _due(db, rid) > clock.now() or not repeat
    clock.freeze(now + timedelta(minutes=5))
    await svc.check_due()
    got = _due(db, rid)
    if repeat == "monthly":
        assert (got.day, got.hour) == (5, 21) and now < got < now + timedelta(days=32)
    else:
        assert f"{got:%Y-%m-%d %H:%M}" == then
    assert db.one("SELECT status FROM reminders WHERE id=?", (rid,))["status"] == "pending"


async def test_a_daily_one_in_the_hour_that_is_skipped_goes_back_to_its_time(db) -> None:  # type: ignore[no-untyped-def]
    svc, clock = _service(db, datetime(2027, 3, 12, 20, 0, tzinfo=CT))
    rid = svc.add("Night pills", datetime(2027, 3, 13, 2, 30, tzinfo=CT), repeat="daily")["id"]
    rang = []
    for _ in range(4):
        clock.freeze(datetime.fromtimestamp(_due(db, rid).timestamp() + 1, tz=CT))
        assert await svc.check_due()
        rang.append(f"{clock.now():%d %H:%M}")
    assert rang == ["13 02:30", "14 03:30", "15 02:30", "16 02:30"]


def test_words_around_a_clock_change() -> None:
    twice = datetime(2027, 11, 7, 1, 30, tzinfo=CT, fold=1)  # the second 1:30 of that night
    assert parse_when("at 1:45 am", twice).timestamp() - twice.timestamp() == 15 * 60
    before = datetime(2027, 3, 10, 9, 0, tzinfo=CT)
    assert f"{parse_when('in 2 weeks', before):%m-%d %H:%M}" == "03-24 09:00"
    assert parse_when("in 48 hours", datetime(2027, 3, 13, 9, tzinfo=CT)).hour == 10  # hours stay hours


def test_february_29_is_never_a_crash() -> None:
    after = date(2028, 4, 5)
    assert due_date("feb 29", after) is None
    assert due_from("send it by Feb 29", after) == ""
    past_date("Feb 29: the filing", date(2028, 12, 31))


def test_an_update_check_marked_in_the_future_is_due(tmp_path: Path) -> None:
    now = [2_000_000_000.0]
    up = Updater(root=tmp_path, now=lambda: now[0])
    up._save_state(checked=now[0])
    assert not up.due()
    now[0] -= 400 * DAY_S  # the clock is put right
    assert up.due()


def test_a_backup_dated_ahead_never_wins(tmp_path: Path) -> None:
    clock, folder, path = Clock(""), tmp_path / "backups", tmp_path / "basil.db"
    today = datetime.now().replace(hour=12)
    db = Database(path)
    db.set_setting("say", "old")
    svc = Backups(db, folder, [], clock)
    clock.freeze(today + timedelta(days=900))
    svc.run()
    clock.freeze(today)
    db.set_setting("say", "new")
    assert svc.due()
    svc.run()
    assert not svc.due() and svc.latest()["date"] == today.date().isoformat()  # type: ignore[index]
    db.close()
    path.write_bytes(b"not a database" * 100)
    for extra in ("-wal", "-shm"):
        path.with_name(path.name + extra).unlink(missing_ok=True)
    assert today.date().isoformat() in recover_database(path, folder)
    back = Database(path)
    assert back.get_setting("say") == "new"
    back.close()
