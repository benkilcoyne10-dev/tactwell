"""Photos, half-written files, a half-done restore and jobs that arrive mid-run. Fakes and temp files only."""
from __future__ import annotations

import os

import pytest

from basil.atomic import write_text
from basil.backup import BackupError, Backups, restore
from basil.brain.engine import Brain
from basil.cos.nightshift import NightShift


def _photo(text: str) -> dict:
    return {"role": "user", "content": [{"type": "image", "source": {"data": text}}, {"type": "text", "text": text}]}


def _images(messages: list[dict]) -> list[str]:
    return [m["content"][0]["source"]["data"] for m in messages if m["content"][0]["type"] == "image"]


def test_only_the_newest_photo_stays_attached() -> None:
    messages = [_photo("a"), _photo("b"), _photo("c")]
    Brain._drop_old_photos(messages, 1)
    assert _images(messages) == ["c"] and messages[0]["content"][1]["text"] == "a"
    Brain._drop_old_photos(messages, 0)
    assert _images(messages) == []


def test_a_failed_write_leaves_the_old_file(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    path = tmp_path / "note.md"
    write_text(path, "old\r\n", newline="")
    assert path.read_bytes() == b"old\r\n"

    def fail(*_a):  # type: ignore[no-untyped-def]
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        write_text(path, "new")
    assert path.read_bytes() == b"old\r\n" and [p.name for p in tmp_path.iterdir()] == ["note.md"]


def test_a_restore_that_stops_part_way_says_the_database_went_back(db, clock, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    db.execute("INSERT INTO settings(key, value) VALUES('probe', 'kept')")
    note = tmp_path / "key_dates.yaml"
    note.write_text("old", encoding="utf-8")
    Backups(db, tmp_path / "backups", [note], clock).run()

    def locked(*_a):  # type: ignore[no-untyped-def]
        raise OSError("locked")

    (tmp_path / "live").mkdir()
    monkeypatch.setattr("basil.backup.shutil.move", locked)
    day = tmp_path / "backups" / clock.now().date().isoformat()
    with pytest.raises(BackupError, match="WAS restored"):
        restore(day, tmp_path / "live" / "basil.db", [note])


def test_a_job_queued_during_the_night_shift_survives(db, clock) -> None:  # type: ignore[no-untyped-def]
    shift = NightShift.__new__(NightShift)
    stored = [{"id": "n1", "status": "queued"}]
    shift.jobs = lambda: [dict(j) for j in stored]
    shift._save = lambda jobs: stored.__setitem__(slice(None), jobs)
    worked = shift.jobs()
    stored.append({"id": "n2", "status": "queued"})
    worked[0]["status"] = "done"
    shift._keep(worked)
    assert [(j["id"], j["status"]) for j in stored] == [("n1", "done"), ("n2", "queued")]


def test_an_asked_review_does_not_bring_the_scheduled_one_back(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.review import DAYS, WeeklyReview

    review = WeeklyReview.__new__(WeeklyReview)
    review.db, review.clock, review.day, review.at = db, clock, DAYS[clock.now().weekday()], "00:00"
    review.latest = lambda: {"week_of": review._week_start().isoformat(), "reason": "asked"}
    assert review.due()
    db.set_setting("review.scheduled_week", review._week_start().isoformat())
    assert not review.due()


async def test_a_house_blip_never_costs_the_morning_briefing() -> None:
    from basil import protocols

    class Home:
        lights = 0

        async def set_light(self, *a, **k):  # type: ignore[no-untyped-def]
            self.lights += 1
            raise OSError("blip")

        async def set_house_mode(self, *a, **k):  # type: ignore[no-untyped-def]
            raise ValueError("not mapped")

    said: list[int] = []

    async def briefing() -> None:
        said.append(1)

    home = Home()
    await protocols._sunrise(home, "bedroom", 0.001, [{"do": "mode", "mode": "home"}, {"do": "briefing"}],
                             {"briefing": briefing}, "test", step_s=0.02)
    assert home.lights == 4 and said == [1]


def test_a_mistyped_wake_setting_never_stops_basil(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.protocols import WakeUp

    assert WakeUp(clock, db, "06:45", "mon - fri", None).days == {"mon", "tue", "wed", "thu", "fri"}
    assert WakeUp(clock, db, "06:45", "weekday-ish", None).days == set()
    assert not WakeUp(clock, db, "quarter to 7", "mon-fri", None).due()


async def test_home_assistant_mcp_is_tried_again_until_it_answers(settings, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import asyncio
    from types import SimpleNamespace

    from basil.app import BasilApp
    from basil.hal import ha_mcp

    tries: list[int] = []

    class Client:
        def __init__(self, *_a) -> None:  # type: ignore[no-untyped-def]
            pass

        async def initialize(self) -> None:
            tries.append(1)
            if len(tries) < 3:
                raise OSError("not up yet")

    async def register(*_a, **_k):  # type: ignore[no-untyped-def]
        return ["tool"]

    real = asyncio.sleep
    monkeypatch.setattr(ha_mcp, "MCPClient", Client)
    monkeypatch.setattr(ha_mcp, "register_mcp_tools", register)
    monkeypatch.setattr(asyncio, "sleep", lambda _s: real(0))
    app = SimpleNamespace(settings=settings, registry=None, confirmations=None)
    await BasilApp._start_ha_mcp(app)  # type: ignore[arg-type]
    await asyncio.wait_for(app._ha_mcp_retry, 1)
    assert len(tries) == 3

