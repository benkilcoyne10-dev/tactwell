"""Restore drill: the newest backup is restored into a scratch folder and read back, weekly."""
from __future__ import annotations

import os
import shutil
import sqlite3
import stat
import time
import zipfile
from datetime import timedelta

from basil import backup
from basil.backup import Backups
from basil.selfcheck import SelfCheck


def _backups(db, clock, tmp_path):  # type: ignore[no-untyped-def]
    plan = tmp_path / "key_dates.yaml"
    plan.write_text("dates: []\n", encoding="utf-8")
    db.execute("INSERT INTO settings(key, value) VALUES('probe', 'kept')")
    b = Backups(db, tmp_path / "backups", [plan], clock)
    b.run()
    return b, tmp_path / "backups" / clock.now().date().isoformat()


def test_a_good_backup_passes_and_leaves_nothing_behind(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    b, day = _backups(db, clock, tmp_path)
    before = sorted(p.name for p in day.iterdir())
    out = b.drill()
    assert out["ok"] and out["problems"] == [] and "rows read back" in out["line"]
    assert sorted(p.name for p in day.iterdir()) == before and not list((tmp_path / "backups").glob(".drill-*"))


def test_damage_is_named(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    b, day = _backups(db, clock, tmp_path)
    (day / "basil.db").write_bytes(b"not a database" * 100)
    (day / "key_dates.yaml").unlink()
    snaps = tmp_path / "snapshots"
    snaps.mkdir()
    (snaps / "broken.zip").write_bytes(b"half a zip")
    assert b.drill()["problems"][-1] == "key_dates.yaml is missing"  # a zip this new may still be being written
    old = time.time() - 3600
    os.utime(snaps / "broken.zip", (old, old))
    out = b.drill()
    assert not out["ok"] and "the database can't be read" in out["line"]
    assert "code snapshot broken.zip can't be opened" in out["problems"]
    with zipfile.ZipFile(snaps / "broken.zip", "w") as zf:
        zf.writestr("a.py", "x = 1")
    os.utime(snaps / "broken.zip", (old, old))
    assert not any("snapshot" in p for p in b.drill()["problems"])
    shutil.rmtree(tmp_path / "backups")
    assert b.drill()["problems"] == ["there's no backup to restore"]


def test_weekly_and_again_until_a_failed_one_passes(db, clock, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    b, day = _backups(db, clock, tmp_path)
    runs: list[int] = []
    real = b.drill
    monkeypatch.setattr(b, "drill", lambda: (runs.append(1), real())[1])
    assert b.drill_if_due()["ok"] and b.drill_if_due()["ok"] and len(runs) == 1
    now = clock.now()
    monkeypatch.setattr(clock, "now", lambda: now + timedelta(days=7))
    b.drill_if_due()
    assert len(runs) == 2
    (day / "key_dates.yaml").write_text("a: [", encoding="utf-8")
    monkeypatch.setattr(clock, "now", lambda: now + timedelta(days=14))
    assert not b.drill_if_due()["ok"] and not b.drill_if_due()["ok"] and len(runs) == 4


def test_the_self_check_carries_the_result(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    b, day = _backups(db, clock, tmp_path)
    check = SelfCheck(db, clock, tmp_path, backups=b)
    good = check._backup()
    assert good["status"] == "ok" and "restore drill passed" in good["detail"]
    (day / "basil.db").unlink()
    b.drill()
    bad = check._backup()
    assert bad["status"] == "bad" and bad["detail"] == "restore drill failed: basil.db is missing"


def _stamp(db, ts):  # type: ignore[no-untyped-def]
    db.execute("INSERT INTO episodes(ts, session, role, content) VALUES(?, 'zz', 'user', 'hi')", (ts,))


def test_a_backup_of_the_wrong_day_is_named(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    _stamp(db, clock.now().timestamp() - 5 * 86400)
    b, _ = _backups(db, clock, tmp_path)
    out = b.drill()
    assert not out["ok"] and out["problems"][0].startswith("the newest row in the backup is from ")
    assert "more than 2 days old" in out["line"]


def test_a_recent_row_passes(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    _stamp(db, clock.now().timestamp() - 3600)
    _stamp(db, clock.now().timestamp() - 9 * 86400)
    b, _ = _backups(db, clock, tmp_path)
    assert b.drill()["ok"]


def test_a_copy_that_refuses_a_write_is_named(db, clock, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    b, _ = _backups(db, clock, tmp_path)
    monkeypatch.setattr(backup, "_accepts_write", lambda p: "attempt to write a readonly database")
    out = b.drill()
    assert not out["ok"] and "the restored copy won't take a write (attempt to write a readonly database)" in out["problems"]


def test_the_write_check_rolls_back_and_catches_a_read_only_file(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "copy.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.commit()
    conn.close()
    assert backup._accepts_write(path) == ""
    conn = sqlite3.connect(path)
    assert conn.execute("SELECT COUNT(*) FROM settings").fetchone()[0] == 0  # the probe row never stayed
    conn.close()
    path.chmod(stat.S_IREAD)
    try:
        assert backup._accepts_write(path) != ""
    finally:
        path.chmod(stat.S_IWRITE | stat.S_IREAD)
