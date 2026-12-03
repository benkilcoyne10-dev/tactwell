"""Diagnostics on request: one instant readout from the service map, the log, the database and the backups."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from basil.clock import Clock
from basil.cos.diagnostics import Diagnostics, is_request, last_answer_seconds, last_error
from tests.conftest import CHICAGO


def test_asks() -> None:
    assert is_request("Basil, run diagnostics") and is_request("run a system check") and is_request("diagnostics please")
    assert not is_request("run the dishwasher") and not is_request("what are diagnostics?")


def test_log_and_timing(tmp_path: Path, db) -> None:  # type: ignore[no-untyped-def]
    logf = tmp_path / "basil.log"
    logf.write_text("2026-11-27 08:00:01 INFO basil.app: started\n"
                    "2026-11-27 08:38:10 ERROR basil.server: HUD card TravelCard failed: TypeError: x\n"
                    "2026-11-27 09:00:00 INFO basil.app: fine\n", encoding="utf-8")
    assert last_error(logf) == {"at": "2026-11-27 08:38", "message": "HUD card TravelCard failed: TypeError: x"}
    for ts, session, role in ((100.0, "console", "user"), (103.4, "console", "assistant"),
                              (200.0, "zz-qa", "user"), (201.0, "zz-qa", "assistant")):
        db.execute("INSERT INTO episodes(ts, session, role, content) VALUES (?,?,?,'x')", (ts, session, role))
    assert last_answer_seconds(db) == 3.4  # QA chats never count


class Backups:
    def latest(self) -> dict[str, Any]:
        return {"date": "2026-11-27"}


def test_the_readout(tmp_path: Path, db) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "basil.log").write_text("2026-11-27 08:38:10 ERROR basil.x: boom\n", encoding="utf-8")
    (tmp_path / "basil.db").write_bytes(b"x" * (3 * 1024 * 1024))
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 11, 27, 9, 20, tzinfo=CHICAGO))
    services = [{"label": "Brain", "status": "green", "detail": "ok"}, {"label": "Garmin", "status": "amber",
                                                                       "detail": "sync is stale"}]
    d = Diagnostics(db, clock, tmp_path, lambda: services, lambda: {"cost": 0.62}, lambda: 72.0, Backups())
    said = d.spoken()
    assert said == ("1 of 2 services up; Garmin: sync is stale. $0.62 spent today. Up 1 h 12 m. Last error at 8:38 AM: "
                    "boom. Database 3 MB, last backup 2026-11-27.")
    services[1]["status"] = "green"
    assert d.spoken().startswith("All 2 services up.")
