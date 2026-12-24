"""A database from before today still opens with every column a fresh one has.

tests/fixtures/old_schema.sql is frozen: the tables of an early release with every column added by an upgrade step taken
back out. A column added to a CREATE TABLE with no upgrade step passes every fresh test database and fails here. Don't
regenerate the file to make this pass; add the upgrade step."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from basil.app import BasilApp
from basil.config import Settings
from basil.clock import Clock

OLD = Path(__file__).resolve().parent / "fixtures" / "old_schema.sql"


def columns(path: str) -> dict[str, set[str]]:
    con = sqlite3.connect(path)
    try:
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                            "AND name NOT LIKE 'sqlite_%'")]
        return {t: {r[1] for r in con.execute(f'PRAGMA table_info("{t}")')} for t in tables}
    finally:
        con.close()


def opened(settings: Settings, clock: Clock) -> dict[str, set[str]]:
    app = BasilApp(settings, None, clock=clock, background=False, mcp_config={})
    app.db.conn.close()
    return columns(app.db.path)


def test_an_old_database_gains_every_column(settings: Settings, clock: Clock, tmp_path: Path) -> None:
    fresh = opened(settings, clock)
    for leftover in Path(settings.db_path).parent.glob(Path(settings.db_path).name + "*"):
        leftover.unlink()
    con = sqlite3.connect(settings.db_path)
    con.executescript(OLD.read_text(encoding="utf-8"))
    con.close()
    before = columns(str(settings.db_path))
    assert "provenance" not in before["memories"] and "garmin_activity_id" not in before["lift_sets"]
    upgraded = opened(settings, clock)
    missing = {t: sorted(cols - upgraded.get(t, set())) for t, cols in fresh.items() if cols - upgraded.get(t, set())}
    assert missing == {}
