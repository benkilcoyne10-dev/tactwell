"""A file the last backup held that is gone tonight is said, and the backup that still has it is kept."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from basil.backup import Backups

CHI = ZoneInfo("America/Chicago")


def test_a_file_that_disappears_is_said_and_its_last_copy_is_kept(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    dates = tmp_path / "key_dates.yaml"
    dates.write_text("- Sample birthday: 03-14\n", encoding="utf-8")
    b = Backups(db, tmp_path / "backups", [dates, tmp_path / "never_there.yaml"], clock, keep=2)
    start = datetime(2026, 11, 26, 3, 30, tzinfo=CHI)
    clock.freeze(start)
    b.run()
    assert b.warning == ""  # a file that was never there is not news
    dates.unlink()  # deleted by hand, a sync tool or a bad move
    clock.freeze(start + timedelta(days=1))
    b.run()
    assert "key_dates.yaml" in b.warning and "never_there" not in b.warning
    for d in range(2, 6):  # two weeks of nights later, the last copy is still there
        clock.freeze(start + timedelta(days=d))
        b.run()
    assert (tmp_path / "backups" / "2026-11-26" / "key_dates.yaml").is_file()
