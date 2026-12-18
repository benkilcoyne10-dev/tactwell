"""A file another program holds open is left out and said; the database is still backed up and old days kept."""
from __future__ import annotations

import shutil
from datetime import datetime

from basil import backup
from basil.db import Database


def test_a_locked_folder_never_costs_the_database_backup(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    class Clock:
        def now(self) -> datetime:
            return datetime(2026, 12, 12, 3, 0)

    def locked(src, dst, *a, **k):  # type: ignore[no-untyped-def]
        dst.mkdir()
        (dst / "half.txt").write_text("x")
        raise shutil.Error([(str(src), str(dst), "held open")])

    docs, note = tmp_path / "workspace", tmp_path / "note.yaml"
    docs.mkdir()
    note.write_text("a: 1")
    older = tmp_path / "backups" / "2026-12-01"
    older.mkdir(parents=True)
    db = Database(tmp_path / "basil.db")
    db.set_setting("k", "v")
    monkeypatch.setattr(backup.shutil, "copytree", locked)
    keeper = backup.Backups(db, tmp_path / "backups", [docs, note], Clock(), keep=1)
    info = keeper.run()
    assert info["files"] == ["basil.db", "note.yaml"]
    assert "workspace" in keeper.warning and older.is_dir()
    assert keeper.due()  # tried again the same day
    monkeypatch.undo()
    keeper.run()
    assert not keeper.due() and not keeper.warning


def test_entries_with_one_name_never_write_over_each_other(tmp_path, settings) -> None:  # type: ignore[no-untyped-def]
    names = [f.name for f in backup.backup_files(settings)] + ["basil.db"]
    assert len(set(names)) == len(names)  # restore finds each entry by its name alone

    class Clock:
        def now(self) -> datetime:
            return datetime(2026, 12, 12, 3, 0)

    first, second = tmp_path / "a" / "note.yaml", tmp_path / "b" / "note.yaml"
    for f in (first, second):
        f.parent.mkdir()
        f.write_text(f.parent.name)
    keeper = backup.Backups(Database(tmp_path / "basil.db"), tmp_path / "backups", [first, second], Clock())
    keeper.run()
    assert (tmp_path / "backups" / "2026-12-12" / "note.yaml").read_text() == "a"
    assert "note.yaml" in keeper.warning
