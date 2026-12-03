"""A backup that can't be read never pushes a good one out, a damaged database comes back, and a restore
moves what it replaces. Temp files only."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from basil.app import BasilApp
from basil.backup import BackupError, Backups, recover_database, restore
from basil.db import Database

CHI = ZoneInfo("America/Chicago")


def _at(clock, day: int) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(datetime(2026, 11, 26, 4, tzinfo=CHI) + timedelta(days=day))


def _fill(db, n: int) -> None:  # type: ignore[no-untyped-def]
    for i in range(n):
        db.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, 'x')", (f"probe{i}",))


def test_a_copy_that_does_not_read_back_replaces_nothing(db, clock, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    _fill(db, 5)
    b = Backups(db, tmp_path / "backups", [], clock, keep=1)
    _at(clock, 0)
    b.run()

    def bad(path):  # type: ignore[no-untyped-def]
        if ".partial" in str(path):
            raise ValueError("integrity check: page 3 is wrong")
        return 1, 5

    monkeypatch.setattr("basil.backup._read_db", bad)
    _at(clock, 1)
    with pytest.raises(BackupError):
        b.run()
    assert sorted(p.name for p in (tmp_path / "backups").iterdir()) == ["2026-11-26"]  # no partial left either


def test_a_shrunken_database_keeps_every_older_backup_once(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    _fill(db, 40)
    b = Backups(db, tmp_path / "backups", [], clock, keep=1)
    _at(clock, 0)
    b.run()
    db.execute("DELETE FROM settings")
    _fill(db, 2)
    _at(clock, 1)
    b.run()
    assert "kept every older one" in b.warning and b.latest()["kept"] == 2
    _at(clock, 2)
    b.run()
    assert not b.warning and b.latest()["kept"] == 1


async def test_a_failed_backup_is_said_once_a_day(db, clock, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    said: list[str] = []

    async def notify(text: str) -> None:
        said.append(text)

    def fail() -> None:
        raise OSError("disk full")

    b = Backups(db, tmp_path / "backups", [], clock)
    b.notify = notify
    monkeypatch.setattr(b, "run", fail)
    _at(clock, 0)
    await b.tick()
    await b.tick()
    assert len(said) == 1 and "OSError" in said[0]


def _backed_up(tmp_path, clock):  # type: ignore[no-untyped-def]
    path = tmp_path / "data" / "basil.db"
    db = Database(path)
    db.execute("INSERT INTO settings(key, value) VALUES('probe', 'kept')")
    folder = tmp_path / "data" / "backups"
    note = tmp_path / "data" / "key_dates.yaml"
    note.write_text("old", encoding="utf-8")
    _at(clock, 0)
    Backups(db, folder, [note], clock).run()
    db.close()
    return path, folder, note


def _probe(path) -> str:  # type: ignore[no-untyped-def]
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT value FROM settings WHERE key='probe'").fetchone()[0]
    finally:
        conn.close()


def test_a_damaged_or_vanished_database_comes_back(clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    path, folder, _ = _backed_up(tmp_path, clock)
    assert recover_database(path, folder) == ""  # healthy: untouched
    path.write_bytes(b"not a database" * 500)
    assert "damaged" in recover_database(path, folder) and _probe(path) == "kept"
    kept = list(path.parent.glob("damaged-*/basil.db"))
    assert kept and kept[0].read_bytes().startswith(b"not a database")
    path.unlink()
    assert "missing" in recover_database(path, folder) and _probe(path) == "kept"


def test_nothing_to_restore_from(tmp_path) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "basil.db"
    assert recover_database(path, tmp_path / "backups") == ""  # a first start
    path.write_bytes(b"not a database" * 500)
    with pytest.raises(BackupError):
        recover_database(path, tmp_path / "backups")
    assert path.read_bytes().startswith(b"not a database")


def test_restore_refuses_an_open_database_then_moves_what_it_replaces(clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    path, folder, note = _backed_up(tmp_path, clock)
    live = Database(path)
    live.execute("UPDATE settings SET value='newer' WHERE key='probe'")
    note.write_text("newer", encoding="utf-8")
    with pytest.raises(BackupError, match="open"):
        restore(folder / "2026-11-26", path, [note])
    live.close()
    aside = restore(folder / "2026-11-26", path, [note])
    assert _probe(path) == "kept" and note.read_text(encoding="utf-8") == "old"
    assert _probe(aside / "basil.db") == "newer" and (aside / "key_dates.yaml").read_text(encoding="utf-8") == "newer"


async def test_a_broken_mcp_config_never_stops_basil_starting(settings, clock, fake_client) -> None:  # type: ignore[no-untyped-def]
    broken = settings.data_dir / "mcp.json"
    broken.write_text("{not json", encoding="utf-8")
    settings.mcp_config = str(broken)
    app = BasilApp(settings, fake_client, clock=clock, background=False)
    assert any("mcp.json" in n for n in app.startup_notes)
    await app.start()
    await app.stop()
