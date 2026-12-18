"""Self-maintenance: honest checks, only safe fixes, and a morning notice only when something's off."""
from __future__ import annotations

import asyncio
import json
from collections import namedtuple
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from basil.selfcheck import SelfCheck, log_errors, summary

Usage = namedtuple("Usage", "total used free")


class Clock:
    def __init__(self, at: datetime) -> None:
        self.at = at

    def now(self) -> datetime:
        return self.at


class FakeBackups:
    def __init__(self, day: str | None) -> None:
        self.day = day

    def latest(self) -> dict[str, Any] | None:
        return {"date": self.day, "kept": 9, "files": [], "bytes": 1} if self.day else None


class Job:
    def __init__(self, task: Any) -> None:
        self._task = task
        self.started = 0

    def start(self) -> None:
        self.started += 1
        self._task = "running"


def make(db: Any, tmp_path: Path, *, free_gb: float = 80, services: list[dict[str, Any]] | None = None,
         jobs: list[tuple[str, Any]] | None = None, backup: str | None = "2026-11-27", notes: list | None = None,
         at: datetime = datetime(2026, 11, 27, 4, 5)) -> SelfCheck:
    async def notify(kind: str, text: str) -> None:
        if notes is not None:
            notes.append((kind, text))

    return SelfCheck(db, Clock(at), tmp_path, services=lambda: services or [], jobs=lambda: jobs or [],
                     backups=FakeBackups(backup), notify=notify,
                     disk_usage=lambda p: Usage(500e9, 500e9 - free_gb * 1e9, free_gb * 1e9))


def test_all_clear_is_silent(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    notes: list = []
    check = make(db, tmp_path, notes=notes)
    report = asyncio.run(check.run_and_report())
    assert report["status"] == "ok" and report["summary"] == "All clear."
    assert notes == []  # nothing wrong, nothing said
    assert check.last()["summary"] == "All clear." and not check.due()


def test_problems_are_reported_once_with_the_detail(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    notes: list = []
    red = [{"key": "garmin", "label": "Garmin", "status": "red", "detail": "sync failed", "error": "429 Too Many"},
           {"key": "push", "label": "Push", "status": "green", "detail": "1 device"}]
    check = make(db, tmp_path, free_gb=0.6, services=red, backup="2026-11-23", notes=notes)
    report = asyncio.run(check.run_and_report())
    bad = {c["label"]: c["detail"] for c in report["checks"] if c["status"] == "bad"}
    assert bad == {"Garmin": "sync failed: 429 Too Many", "Disk": "0.6 GB free", "Backups": "last backup 4 days ago"}
    assert notes[0][0] == "selfcheck" and "Garmin (sync failed: 429 Too Many)" in notes[0][1]


def test_crashed_loops_restart_but_lock_watchers_never_do(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    async def scenario() -> tuple[Job, Job, Job, dict[str, Any]]:
        async def boom() -> None:
            raise RuntimeError("socket closed")

        async def fine() -> None:
            return None

        crashed = asyncio.ensure_future(boom())
        lock_crashed = asyncio.ensure_future(boom())
        ended = asyncio.ensure_future(fine())
        await asyncio.sleep(0)
        await asyncio.gather(crashed, lock_crashed, ended, return_exceptions=True)
        inbox, lockpin, done = Job(crashed), Job(lock_crashed), Job(ended)
        report = make(db, tmp_path, jobs=[("inbox", inbox), ("lockpin", lockpin), ("gym", done)]).run()
        return inbox, lockpin, done, report

    inbox, lockpin, done, report = asyncio.run(scenario())
    assert inbox.started == 1 and lockpin.started == 0 and done.started == 0
    by = {c["key"]: c for c in report["checks"]}
    assert by["job:inbox"]["status"] == "fixed" and "RuntimeError: socket closed" in by["job:inbox"]["detail"]
    assert by["job:lockpin"]["status"] == "bad" and "left for you" in by["job:lockpin"]["detail"]
    assert "job:gym" not in by  # a loop that ended on its own isn't stuck
    assert "fixed: inbox restarted" in report["summary"]


def test_unreadable_settings_are_reset_and_kept(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    db.set_setting("push.subscriptions", "[{broken")
    db.set_setting("hb.garmin", json.dumps({"ok_at": 1}))
    db.set_setting("push.action_tokens", "[]")  # parses, but it's the wrong shape
    report = make(db, tmp_path).run()
    assert db.get_setting("push.subscriptions") == "[]" and db.get_setting("selfcheck.bad.push.subscriptions") == "[{broken"
    assert db.get_setting("push.action_tokens") == "{}"
    assert db.get_setting("hb.garmin") == json.dumps({"ok_at": 1})  # good ones untouched
    assert sum(1 for c in report["checks"] if c["status"] == "fixed") == 2


def test_log_errors_counts_only_the_last_day(tmp_path) -> None:  # type: ignore[no-untyped-def]
    log = tmp_path / "basil.log"
    now = datetime(2026, 11, 27, 4, 0)
    log.write_text("\n".join([
        f"{(now - timedelta(days=2)):%Y-%m-%d %H:%M:%S},1 ERROR basil.inbox: old failure",
        f"{(now - timedelta(hours=3)):%Y-%m-%d %H:%M:%S},1 ERROR basil.inbox: gmail 503",
        f"{(now - timedelta(hours=2)):%Y-%m-%d %H:%M:%S},1 ERROR basil.inbox: gmail 503",
        f"{(now - timedelta(hours=1)):%Y-%m-%d %H:%M:%S},1 INFO basil.server: fine",
        f"{(now - timedelta(minutes=5)):%Y-%m-%d %H:%M:%S},1 CRITICAL basil.app: disk full",
    ]), encoding="utf-8")
    n, top = log_errors([log], now - timedelta(days=1))
    assert n == 3 and top[0] == "basil.inbox: gmail 503 (×2)" and top[1] == "basil.app: disk full"


def test_due_once_a_day_after_four(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert not make(db, tmp_path, at=datetime(2026, 11, 27, 3, 30)).due()
    check = make(db, tmp_path, at=datetime(2026, 11, 27, 4, 1))
    assert check.due()
    check.run()
    assert not check.due()
    assert summary([], [], []) == "All clear."
    assert date.fromisoformat(db.get_setting("selfcheck.last_day")) == date(2026, 11, 27)


async def test_selfcheck_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        assert (await (await client.get("/api/selfcheck")).json())["report"] is None
        report = (await (await client.post("/api/selfcheck/run")).json())["report"]
        labels = {c["label"] for c in report["checks"]}
        assert {"Disk", "Database", "Settings", "Errors"} <= labels
        assert (await (await client.get("/api/selfcheck")).json())["report"]["at"] == report["at"]
    finally:
        await client.close()
        await basil.stop()


def test_a_worn_battery_is_said_once_and_again_only_after_it_recovers(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    notes: list = []
    check = make(db, tmp_path, notes=notes)
    check._battery = lambda: (48000, 30000)
    asyncio.run(check.run_and_report())
    asyncio.run(check.run_and_report())
    assert len(notes) == 1 and "62% of what it did new" in notes[0][1]
    check._battery = lambda: (48000, 47000)  # a new battery
    asyncio.run(check.run_and_report())
    check._battery = lambda: (48000, 30000)
    asyncio.run(check.run_and_report())
    assert len(notes) == 2


def test_battery_report_is_read_and_a_blank_one_says_nothing() -> None:
    from basil.cos.power import read_capacity

    report = "<Battery><DesignCapacity>48000</DesignCapacity><FullChargeCapacity>48650</FullChargeCapacity></Battery>"
    assert read_capacity(report) == (48000, 48650)
    assert read_capacity("<BatteryReport/>") is None


async def test_status_ask_reads_the_last_report_and_the_internet_line(db, tmp_path) -> None:  # type: ignore[no-untyped-def]
    check = make(db, tmp_path)
    check = check[0] if isinstance(check, tuple) else check
    assert await check.instant("what's your status", True) == ("I haven't run a self-check yet.", "status")
    check.run()
    check.netwatch = namedtuple("Net", "online summary")(True, lambda: "The internet is up.")
    said = (await check.instant("What is your status?", True))[0]
    assert said.startswith("Self-check today at ") and said.endswith("The internet is up.")
    assert await check.instant("what's your status", False) is None
    assert await check.instant("when was your last self check?", True)
    assert await check.instant("what's my flight status", True) is None
