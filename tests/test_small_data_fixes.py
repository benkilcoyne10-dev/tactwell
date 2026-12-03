"""Bug review Nov 30: midnight tonight, and three ways a second save could erase the first."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from basil.cos.painlog import PainLog
from basil.cos.records import Records
from basil.skills.registry import ToolRegistry
from basil.tools.files import Workspace, register_file_tools
from basil.tools.reminders import parse_when

CHICAGO = ZoneInfo("America/Chicago")


def test_midnight_tonight_is_the_coming_night() -> None:
    now = datetime(2026, 12, 1, 14, tzinfo=CHICAGO)
    for said, day, hour in (("today at midnight", 2, 0), ("tonight at midnight", 2, 0), ("tonight at 12", 2, 0),
                            ("tonight at 1", 2, 1), ("tonight at 8", 1, 20), ("tonight", 1, 20),
                            ("today at noon", 1, 12)):
        due = parse_when(said, now)
        assert (due.day, due.hour) == (day, hour), said
    late = parse_when("tonight at 1", datetime(2026, 12, 2, 0, 30, tzinfo=CHICAGO))  # already past midnight
    assert (late.day, late.hour) == (2, 1)


async def test_two_notes_in_one_minute_both_stay(tmp_path) -> None:  # type: ignore[no-untyped-def]
    registry = ToolRegistry()
    register_file_tools(registry, Workspace(tmp_path))
    write = registry.get("write_note").handler
    first, second = await write({"content": "one"}, None), await write({"content": "two"}, None)
    assert first["path"] != second["path"]
    assert sorted(p.read_text(encoding="utf-8") for p in tmp_path.rglob("*.md")) == ["one", "two"]


def test_a_second_pain_rating_keeps_the_note(db, clock) -> None:  # type: ignore[no-untyped-def]
    pain = PainLog(db, clock)
    pain.log(4, "neck", "slept wrong")
    pain.log(6, "neck")
    assert db.one("SELECT rating, note FROM pain_log") == {"rating": 6, "note": "slept wrong"}


def test_a_filed_photo_never_lands_on_a_later_page(tmp_path, clock) -> None:  # type: ignore[no-untyped-def]
    records = Records(tmp_path / "records", clock)
    jpeg = b"\xff\xd8\xff\xe0" + b"0" * 32
    first = records.save("sheet", "a1", jpeg)
    records.save("sheet", "a1", jpeg + b"keep")
    (records.folder / first["name"]).unlink()
    third = records.save("sheet", "a1", jpeg)
    assert third["n"] == 3 and len(records.list()) == 2
