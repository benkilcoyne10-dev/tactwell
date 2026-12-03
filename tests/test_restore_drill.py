"""Restore drill: the newest backup is restored into a scratch folder and read back, weekly."""
from __future__ import annotations

import os
import shutil
import time
import zipfile
from datetime import timedelta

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
