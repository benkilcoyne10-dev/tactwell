"""Nightly backups: a consistent database copy plus hand-edited files, two weeks kept, no secrets."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from basil.backup import Backups
from basil.cos.privacy import Privacy

CHI = ZoneInfo("America/Chicago")


def test_backup_copies_the_database_and_files_and_keeps_two_weeks(db, clock, tmp_path):
    db.execute("INSERT INTO settings(key, value) VALUES('probe', 'kept')")
    plan = tmp_path / "fresh_start.yaml"
    plan.write_text("items: []\n", encoding="utf-8")
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=secret\n", encoding="utf-8")
    (tmp_path / "workspace").mkdir()
    (tmp_path / "workspace" / "note.md").write_text("mine", encoding="utf-8")
    b = Backups(db, tmp_path / "backups", [plan, tmp_path / "missing.yaml", tmp_path / "workspace"], clock, keep=3)
    assert b.due()  # 10 AM, nothing written yet today
    clock.freeze(datetime(2026, 11, 26, 2, 0, tzinfo=CHI))
    assert not b.due()  # before 3 AM: not yet
    clock.freeze(datetime(2026, 11, 26, 3, 30, tzinfo=CHI))
    assert b.due()
    info = b.run()
    assert info["files"] == ["basil.db", "fresh_start.yaml", "workspace"] and not b.due()
    assert (tmp_path / "backups" / "2026-11-26" / "workspace" / "note.md").read_text(encoding="utf-8") == "mine"
    copy = sqlite3.connect(tmp_path / "backups" / "2026-11-26" / "basil.db")
    assert copy.execute("SELECT value FROM settings WHERE key='probe'").fetchone()[0] == "kept"
    copy.close()
    assert not any(p.name == ".env" for p in (tmp_path / "backups").rglob("*"))  # secrets never copied
    for d in range(1, 6):
        clock.freeze(datetime(2026, 11, 26, 4, tzinfo=CHI) + timedelta(days=d))
        b.run()
    assert b.latest()["kept"] == 3 and b.latest()["date"] == "2026-12-01"


def test_a_failed_swap_keeps_the_backup_already_there(db, clock, tmp_path, monkeypatch):
    backup = Backups(db, tmp_path / "backups", [], clock)
    backup.run()
    day = tmp_path / "backups" / clock.now().date().isoformat()
    (day / "marker").write_text("first", encoding="utf-8")
    real = Path.replace

    def fail_new(self, target):
        if self.name.endswith(".partial"):
            raise OSError("rename refused")
        return real(self, target)

    monkeypatch.setattr(Path, "replace", fail_new)
    with pytest.raises(OSError, match="rename refused"):
        backup.run()
    assert (day / "marker").read_text(encoding="utf-8") == "first"
    monkeypatch.setattr(Path, "replace", real)
    day.replace(day.parent / f".{day.name}.old")  # stopped between the two renames
    monkeypatch.setattr(backup, "_write", lambda tmp: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        backup.run()
    assert (day / "marker").read_text(encoding="utf-8") == "first"


def test_forgetting_conversations_deletes_the_mic_clips(db, tmp_path):
    live = tmp_path / "voice_tests" / "live"
    live.mkdir(parents=True)
    for name in ("a.wav", "b.wav", "c.wav"):
        (live / name).write_bytes(b"RIFF")
    kept = tmp_path / "voice_tests" / "mine.wav"  # recorded on purpose
    kept.write_bytes(b"RIFF")
    (live / "index.jsonl").write_text('{"file": "a.wav", "heard": "the dentist called"}\n'
                                      '{"file": "b.wav", "heard": "lights off"}\n', encoding="utf-8")
    privacy = Privacy(db, tmp_path, None, None)
    privacy.forget_traces("dentist")
    assert sorted(p.name for p in live.glob("*.wav")) == ["b.wav", "c.wav"]
    privacy.forget("conversations")
    assert not list(live.glob("*.wav")) and kept.exists()
