"""Recovery after a dead loop, a dead line, a sleeping laptop and a busy day. Fakes and temp files only."""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from basil import supervise
from basil.cos.programradar import ProgramRadar
from basil.integrations.health import HealthStore
from basil.loopwatch import quiet_dropped_sockets
from basil.memory.curiosity import FAILED_KEY
from basil.netwatch import NetWatch
from basil.selfcheck import SelfCheck
from basil.tools.reminders import ReminderService

CHI = ZoneInfo("America/Chicago")


class Job:
    def __init__(self) -> None:
        self._task = None
        self.runs = 0

    def start(self) -> None:
        async def loop() -> None:
            self.runs += 1
            if self.runs == 1:
                raise ValueError("boom")
            await asyncio.sleep(60)

        self._task = asyncio.get_running_loop().create_task(loop())


async def test_the_self_check_restarts_a_dead_loop_from_its_thread(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    job = Job()
    job.start()
    await asyncio.sleep(0.01)
    check = SelfCheck(db, clock, tmp_path, jobs=lambda: [("job", job)])
    check.at_hour = 25  # its own nightly round stays out of this
    check.start(every_s=3600)
    found = await asyncio.to_thread(check._jobs)
    await asyncio.sleep(0.01)
    assert found[0]["status"] == "fixed" and job.runs == 2 and not job._task.done()
    job._task.cancel()
    await check.stop()


def test_a_restart_that_fails_leaves_the_crash_visible(db, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    dead = SimpleNamespace(done=lambda: True, cancelled=lambda: False, exception=lambda: ValueError("boom"))

    def start() -> None:
        raise RuntimeError("no")

    job = SimpleNamespace(_task=dead, start=start)
    check = SelfCheck(db, clock, tmp_path, jobs=lambda: [("job", job)])
    assert check._jobs()[0]["status"] == "bad" and job._task is dead


async def test_a_good_network_check_sends_what_was_waiting(db) -> None:  # type: ignore[no-untyped-def]
    flushed: list[int] = []

    async def up() -> bool:
        return True

    async def flush() -> None:
        flushed.append(1)

    watch = NetWatch(db, None)
    watch._probe = up
    watch.on_up = flush
    await watch.check()
    await watch.check()
    assert len(flushed) == 2


async def test_a_program_check_with_nothing_reachable_keeps_its_date(db, clock) -> None:  # type: ignore[no-untyped-def]
    radar = ProgramRadar(db, clock)

    async def nothing():  # type: ignore[no-untyped-def]
        return [], {"Grants.gov": "OSError: offline"}, ["Grants.gov"]

    radar._gather = nothing
    assert (await radar.check())["unreachable"] and not radar.state().get("last_check")


def test_two_unusable_reflections_end_the_night(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.memory.curiosity import Curiosity

    c = Curiosity.__new__(Curiosity)
    c.db, c.clock, c.reflect_time = db, clock, "09:00"
    assert c.due()
    db.set_setting(FAILED_KEY, f"{clock.now().date().isoformat()}:2")
    assert not c.due()
    clock.freeze(clock.now() + timedelta(days=1))
    assert c.due()


async def test_a_reminder_cancelled_during_delivery_stays_cancelled(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    service = ReminderService(db, bus, clock)
    said: list[str] = []
    first = service.add("one", clock.now() + timedelta(minutes=1))
    second = service.add("two", clock.now() + timedelta(minutes=2))

    async def notify(payload):  # type: ignore[no-untyped-def]
        said.append(payload["text"])
        db.execute("UPDATE reminders SET status='cancelled' WHERE id=?", (second["id"],))

    service.notify = notify
    clock.freeze(clock.now() + timedelta(minutes=3))
    await service.check_due()
    assert said == ["one"] and first["id"] != second["id"]
    assert db.one("SELECT status FROM reminders WHERE id=?", (second["id"],))["status"] == "cancelled"


def test_a_big_log_rotates_between_runs(tmp_path) -> None:  # type: ignore[no-untyped-def]
    log = tmp_path / "basil.log"
    log.write_text("x" * 100, encoding="utf-8")
    supervise.rotate_if_big(log, 1000)
    assert log.exists()
    supervise.rotate_if_big(log, 10)
    assert not log.exists() and (tmp_path / "basil.log.1").exists()


def test_supervisor_keeps_watching_after_a_child_exit(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Another copy answers after the child exits: wait, then start Basil again once it stops."""
    monkeypatch.setattr(supervise, "LOGS", tmp_path)
    monkeypatch.setattr(supervise.os, "chdir", lambda _p: None)
    starts: list[int] = []

    def fake_popen(*_a, **_k):  # type: ignore[no-untyped-def]
        starts.append(1)
        return SimpleNamespace(wait=lambda timeout=None: 0)

    def fake_sleep(_s):  # type: ignore[no-untyped-def]
        if len(starts) >= 2:
            raise StopIteration  # second launch reached: stop the endless loop
    monkeypatch.setattr(supervise.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(supervise.time, "sleep", fake_sleep)
    import pytest
    # before the first start, then after the child exits: another copy answers twice, then stops
    ups = iter([False, True, True, False, False])
    monkeypatch.setattr(supervise, "basil_up", lambda port=8765: next(ups))
    with pytest.raises(StopIteration):
        supervise.main([])
    assert len(starts) == 2


def test_two_writes_to_a_new_health_day_merge(db) -> None:  # type: ignore[no-untyped-def]
    store = HealthStore(db)
    store.upsert_daily("2026-11-26", steps=10)
    store.upsert_daily("2026-11-26", "garmin", sleep_score=80)
    row = db.one("SELECT * FROM health_daily WHERE date='2026-11-26'")
    assert (row["steps"], row["sleep_score"], row["source"]) == (10, 80, "garmin")


def test_a_dropped_socket_is_not_an_error(caplog) -> None:  # type: ignore[no-untyped-def]
    passed: list[dict] = []
    loop = SimpleNamespace(default_exception_handler=passed.append)

    class Handle:
        _callback = None

        def __repr__(self) -> str:
            return "<Handle _ProactorBasePipeTransport._call_connection_lost()>"

    with caplog.at_level(logging.ERROR):
        quiet_dropped_sockets(loop, {"exception": ConnectionResetError(), "handle": Handle()})
    quiet_dropped_sockets(loop, {"exception": ValueError(), "handle": Handle()})
    assert len(passed) == 1 and not caplog.records


def test_recent_snapshots_outlive_the_count(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("snap", Path(__file__).parent.parent / "scripts" / "snapshot.py")
    snap = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(snap)
    monkeypatch.setattr(snap, "ROOT", tmp_path)
    monkeypatch.setattr(snap, "OUT", tmp_path / "snaps")
    monkeypatch.setattr(snap, "KEEP", 1)
    monkeypatch.setattr(snap, "members", lambda: [])
    monkeypatch.setattr(snap, "scan", lambda files, token: ([], []))
    monkeypatch.setattr(snap, "api_token", lambda: "")
    snap.OUT.mkdir()
    old, recent = snap.OUT / "20200101-old.zip", snap.OUT / "20200102-recent.zip"
    old.write_bytes(b"x")
    recent.write_bytes(b"x")
    week_ago = (datetime.now() - timedelta(days=7)).timestamp()
    os.utime(old, (week_ago, week_ago))
    snap.snapshot("now")
    assert not old.exists() and recent.exists()


def test_a_timer_across_the_clock_change_runs_its_real_length() -> None:
    from basil.tools.reminders import parse_when

    before = datetime(2026, 11, 1, 0, 50, tzinfo=CHI)  # clocks fall back at 2 AM
    due = parse_when("in 90 minutes", before)
    assert due.timestamp() - before.timestamp() == 5400


def test_the_supervisor_logs_follow_the_data_dir(tmp_path, monkeypatch):
    from basil import supervise

    monkeypatch.setattr(supervise, "ROOT", tmp_path)
    monkeypatch.delenv("BASIL_DATA_DIR", raising=False)
    assert supervise.log_dir() == tmp_path / "data" / "logs"
    (tmp_path / ".env").write_text(f"BASIL_DATA_DIR={tmp_path / 'elsewhere'}\n", encoding="utf-8")
    assert supervise.log_dir() == tmp_path / "elsewhere" / "logs"
