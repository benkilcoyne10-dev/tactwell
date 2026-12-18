"""The disk fills on a date: said once, from one reading a day. Nothing is deleted."""

from datetime import datetime, timedelta
from types import SimpleNamespace as NS

from basil.db import Database
from basil.selfcheck import SelfCheck


def test_said_once_when_the_disk_fills_within_two_weeks(tmp_path) -> None:  # type: ignore[no-untyped-def]
    now, free = [datetime(2026, 12, 1, 4, 0)], [100.0]
    db = Database(tmp_path / "b.db")
    (tmp_path / "data" / "snapshots").mkdir(parents=True)
    check = SelfCheck(db, NS(now=lambda: now[0]), tmp_path / "data",
                      disk_usage=lambda _: NS(free=free[0] * 1e9))
    assert check._disk_check() == check._disk_check() and check._disk_check()["status"] == "ok"
    for _ in range(5):
        now[0] += timedelta(days=1)
        free[0] -= 10  # 50 GB left, 10 a day
        got = check._disk_check()
    assert got["status"] == "warn" and "full around Dec 11" in got["detail"]
    assert "aren't what's filling it" in got["detail"]
    again = check._disk_check()
    assert again["status"] == "ok" and "full around" in again["detail"]  # in Systems, no second notice
    free[0] = 90.0  # cleared out: nothing to say
    assert check._disk_check()["detail"] == "90.0 GB free"
    db.close()
