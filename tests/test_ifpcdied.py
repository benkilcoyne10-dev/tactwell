""""What would I lose if this PC died?" names what only this disk holds."""

import os
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from basil.app import BasilApp
from basil.cos.ifpcdied import IfPcDied, code_line


def fake(remote="origin\n", unpushed="2\n", status=" M a.py\n"):
    return lambda repo, *args: {"remote": remote, "rev-list": unpushed, "status": status}[args[0]]


def test_code_line(tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert code_line(tmp_path, fake()) == "Of my code: 2 commits never pushed and 1 file change never committed."
    assert code_line(tmp_path, fake(unpushed="0\n", status="")).startswith("My code is all on the remote")
    assert code_line(tmp_path, fake(remote="")) == "My code has no copy off this PC."
    assert code_line(tmp_path, fake(unpushed="?")) == "I couldn't ask Git what's been pushed."


async def test_asking(settings, fake_client, clock) -> None:  # type: ignore[no-untyped-def]
    app = BasilApp(settings, client=fake_client, clock=clock, background=False)
    app.ifpcdied.run = fake()
    ask = app.instant.answer
    said = await ask("If this PC died today, what would I lose?", True)
    assert said is not None and "on this disk" in said and "2 commits never pushed" in said
    assert said.endswith("No restore has been proven yet.")
    assert await ask("what would I lose if my laptop got stolen", True)
    assert await ask("what would I lose", True) is None
    assert await ask("what would I lose if this PC died", False) is None


async def test_are_my_backups_good_names_the_drill_and_the_house_backup() -> None:
    saved = {"at": "2026-12-10", "ok": True, "problems": []}
    house = SimpleNamespace(last=datetime(2026, 12, 12, 3), clock=SimpleNamespace(now=lambda: datetime(2026, 12, 13, 9)))
    box = IfPcDied(SimpleNamespace(_saved=lambda key: saved), Path("."), house=house)
    assert await box.instant("Basil, are my backups good?", True) == (
        "My last restore drill, December 10, passed. Home Assistant's last automatic backup was yesterday.",
        "backups_good")
    saved.update(ok=False, problems=["basil.db is missing"])
    house.last = None
    assert (await box.instant("check my backups", True))[0] == (  # type: ignore[index]
        "My last restore drill, December 10, failed: basil.db is missing.")
    saved.clear()
    assert (await box.instant("are the backups ok", True))[0] == "No restore drill has run yet."  # type: ignore[index]
    assert await box.instant("are my backups good", False) is None


async def test_backups_question_reaches_the_app(settings, fake_client, clock) -> None:  # type: ignore[no-untyped-def]
    app = BasilApp(settings, client=fake_client, clock=clock, background=False)
    said = await app.instant.answer("Basil, are my backups good?", True)
    assert said is not None and "restore drill" in said and app.ifpcdied.house is app.habackup
    last = await app.instant.answer("Basil, when was your last backup?", True)
    assert last is not None and "backup" in last


async def test_when_was_the_last_backup(tmp_path) -> None:  # type: ignore[no-untyped-def]
    latest: dict = {}
    box = IfPcDied(SimpleNamespace(latest=lambda: latest, folder=tmp_path), Path("."))
    assert await box.instant("when was your last backup?", True) == ("I haven't made a backup yet.", "last_backup")
    latest["date"] = "2026-12-13"
    assert (await box.instant("Basil, when did you last back up", True))[0] == (  # type: ignore[index]
        "My last backup was Sunday, December 13. It's kept on this PC.")
    db = tmp_path / "2026-12-13" / "basil.db"
    db.parent.mkdir()
    db.write_bytes(b"")
    stamp = datetime(2026, 12, 13, 3, 5).timestamp()
    os.utime(db, (stamp, stamp))
    assert "December 13 at 3:05 AM." in (await box.instant("when was the latest backup", True))[0]  # type: ignore[index]
    assert await box.instant("when was your last backup", False) is None
