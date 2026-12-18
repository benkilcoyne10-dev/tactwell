"""Nightly backups, restore and the restore drill (backup.py): edges the other tests left open.

Connections that must be closed (an open one keeps the file locked on Windows), an empty database file counting as
missing, a damaged backup never being restored, how many days are kept, leftovers of an interrupted run or drill,
an empty copy, a failed copy, a snapshot with a damaged file, and the nightly loop.
"""
from __future__ import annotations

import asyncio
import os
import sqlite3
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from basil import backup
from basil.backup import Backups, BackupError, recover_database, restore

CHI = ZoneInfo("America/Chicago")


class _Tracked(sqlite3.Connection):
    opened: list["_Tracked"] = []

    def __init__(self, *a: Any, **k: Any) -> None:
        super().__init__(*a, **k)
        self.closed = False
        _Tracked.opened.append(self)

    def close(self) -> None:
        self.closed = True
        super().close()


@pytest.fixture
def tracked(monkeypatch: pytest.MonkeyPatch) -> list[_Tracked]:
    """Every connection backup.py opens, to check it was closed."""
    real = sqlite3.connect
    _Tracked.opened = []

    def connect(*a: Any, **k: Any) -> sqlite3.Connection:
        return real(*a, factory=_Tracked, **k)

    monkeypatch.setattr(backup.sqlite3, "connect", connect)
    return _Tracked.opened


def _good_db(path: Path, rows: int = 2) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t(x)")
    conn.executemany("INSERT INTO t VALUES(?)", [(i,) for i in range(rows)])
    conn.commit()
    conn.close()
    return path


def test_every_connection_is_closed(db, clock, tmp_path, tracked) -> None:  # type: ignore[no-untyped-def]
    live = _good_db(tmp_path / "live" / "basil.db")
    assert recover_database(live, tmp_path / "backups") == ""  # _opens
    assert backup._in_use(live) is False
    Backups(db, tmp_path / "backups", [], clock).run()  # _write's copy and its read-back
    assert tracked and all(c.closed for c in tracked)


def test_an_empty_database_file_counts_as_missing(tmp_path) -> None:  # type: ignore[no-untyped-def]
    _good_db(tmp_path / "backups" / "2026-11-25" / "basil.db")
    live = tmp_path / "data" / "basil.db"
    live.parent.mkdir()
    live.write_bytes(b"")
    note = recover_database(live, tmp_path / "backups")
    assert "was missing" in note and "2026-11-25" in note
    assert backup._read_db(live)[1] == 2


def test_a_busy_database_is_left_alone(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    live = _good_db(tmp_path / "basil.db")

    def busy(_path: Path) -> bool:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(backup, "_opens", busy)
    assert recover_database(live, tmp_path / "backups") == ""


def test_a_damaged_backup_is_never_restored(tmp_path) -> None:  # type: ignore[no-untyped-def]
    day = tmp_path / "backups" / "2026-11-25"
    day.mkdir(parents=True)
    (day / "basil.db").write_bytes(b"not a database" * 200)
    live = _good_db(tmp_path / "data" / "basil.db", rows=3)
    with pytest.raises(BackupError, match="can't be read"):
        restore(day, live, [])
    assert backup._read_db(live)[1] == 3


def test_restore_makes_missing_folders_for_files(tmp_path) -> None:  # type: ignore[no-untyped-def]
    day = tmp_path / "backups" / "2026-11-25"
    _good_db(day / "basil.db")
    (day / "key_dates.yaml").write_text("dates: []\n", encoding="utf-8")
    live = _good_db(tmp_path / "data" / "basil.db", rows=1)
    target = tmp_path / "data" / "new" / "deeper" / "key_dates.yaml"
    restore(day, live, [target])
    assert target.read_text(encoding="utf-8") == "dates: []\n"


def test_fourteen_days_are_kept_by_default(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    b = Backups(db, tmp_path / "backups", [], clock)
    start = datetime(2026, 11, 1, 4, tzinfo=CHI)
    for d in range(16):
        clock.freeze(start + timedelta(days=d))
        b.run()
    kept = sorted(p.name for p in (tmp_path / "backups").iterdir())
    assert len(kept) == 14 and kept[0] == "2026-11-03" and kept[-1] == "2026-11-16"


def test_a_stale_old_copy_beside_its_day_is_removed(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    folder = tmp_path / "backups"
    _good_db(folder / "2026-11-20" / "basil.db")
    (folder / ".2026-11-20.old").mkdir()
    Backups(db, folder, [], clock).run()
    assert not (folder / ".2026-11-20.old").exists() and (folder / "2026-11-20" / "basil.db").is_file()


def test_a_read_back_failure_message_is_short(db, clock, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def broken(_path: Path) -> tuple[int, int]:
        raise ValueError("x" * 500)

    monkeypatch.setattr(backup, "_read_db", broken)
    with pytest.raises(BackupError) as err:
        Backups(db, tmp_path / "backups", [], clock).run()
    assert len(str(err.value)) == 200 and str(err.value).startswith("Tonight's backup didn't read back")


def _with_backup(db, clock, tmp_path) -> Backups:  # type: ignore[no-untyped-def]
    db.execute("INSERT INTO settings(key, value) VALUES('probe', 'kept')")
    b = Backups(db, tmp_path / "backups", [], clock)
    b.run()
    return b


def test_the_drill_clears_an_old_scratch_folder(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    b = _with_backup(db, clock, tmp_path)
    (tmp_path / "backups" / ".drill-left-over").mkdir()
    assert b.drill()["ok"]
    assert not list((tmp_path / "backups").glob(".drill-*"))


def test_the_drill_names_an_empty_copy(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    b = _with_backup(db, clock, tmp_path)
    day = tmp_path / "backups" / clock.now().date().isoformat()
    (day / "basil.db").unlink()
    _good_db(day / "basil.db", rows=0)
    out = b.drill()
    # 0.2.0's drill also tries a write on the restored copy, which an empty one fails too
    assert out["problems"][0] == "the database copy is empty" and not out["ok"]


def test_the_drill_names_a_failed_copy(db, clock, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    b = _with_backup(db, clock, tmp_path)

    def refuse(*_a: Any, **_k: Any) -> None:
        raise PermissionError("denied")

    monkeypatch.setattr(backup.shutil, "copytree", refuse)
    assert b.drill()["problems"] == ["the copy failed (PermissionError)"]


def _snapshot(tmp_path: Path, age: float, damaged: bool) -> Path:
    snaps = tmp_path / "snapshots"
    snaps.mkdir(exist_ok=True)
    path = snaps / "code.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("a.py", "x = 1\n" * 50)
    if damaged:
        data = bytearray(path.read_bytes())
        at = data.index(b"x = 1")
        data[at] = ord("y")  # the stored bytes no longer match their CRC
        path.write_bytes(bytes(data))
    old = time.time() - age
    os.utime(path, (old, old))
    return path


def test_the_drill_names_a_snapshot_with_a_damaged_file(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    b = _with_backup(db, clock, tmp_path)
    _snapshot(tmp_path, 3600, damaged=True)
    assert b.drill()["problems"] == ["code snapshot code.zip has a damaged file"]


def test_a_snapshot_just_over_ten_minutes_old_is_read(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    b = _with_backup(db, clock, tmp_path)
    _snapshot(tmp_path, 600.6, damaged=True)
    assert b.drill()["problems"] == ["code snapshot code.zip has a damaged file"]
    _snapshot(tmp_path, 300, damaged=True)
    assert b.drill()["ok"]  # still being written, perhaps: not judged yet


async def test_nothing_is_said_when_there_is_no_problem(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    b = _with_backup(db, clock, tmp_path)
    said: list[str] = []

    async def notify(text: str) -> None:
        said.append(text)

    b.notify = notify
    await b.tick()  # today's backup exists: nothing due, nothing wrong
    assert said == []


async def test_the_nightly_loop_ticks_and_stops(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    b = Backups(db, tmp_path / "backups", [], clock)
    ticks: list[int] = []

    async def tick() -> None:
        ticks.append(1)

    b.tick = tick  # type: ignore[method-assign]
    b.start(every_s=0.01)
    for _ in range(100):
        if len(ticks) >= 2:
            break
        await asyncio.sleep(0.01)
    assert len(ticks) >= 2
    await asyncio.wait_for(b.stop(), timeout=5)
    assert b._task is not None and b._task.done()
