"""Self-healing: crashed loops are restarted and verified; the user hears only about the ones that couldn't be fixed."""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

from basil.watchdog import GIVE_UP, Watchdog


class Clock:
    def now(self) -> datetime:
        return datetime(2026, 11, 29, 9, 0)


class Loop:
    """A background loop like Basil's: start() makes a task; crash() ends it with an error."""

    def __init__(self, dies_on_start: bool = False, start_raises: bool = False) -> None:
        self._task: asyncio.Task[Any] | None = None
        self.starts = 0
        self.dies_on_start, self.start_raises = dies_on_start, start_raises

    def start(self) -> None:
        self.starts += 1
        if self.start_raises:
            raise RuntimeError("no config")

        async def run() -> None:
            if self.dies_on_start:
                raise ValueError("bad row")
            await asyncio.sleep(3600)

        self._task = asyncio.get_running_loop().create_task(run())

    async def crash(self) -> None:
        async def boom() -> None:
            raise ConnectionError("gmail reset")

        self._task = asyncio.get_running_loop().create_task(boom())
        await asyncio.sleep(0)
        await asyncio.sleep(0)


def make(db: Any, jobs: dict[str, Loop]) -> tuple[Watchdog, list[str]]:
    said: list[str] = []

    async def notify(kind: str, text: str) -> None:
        said.append(text)

    return Watchdog(db, Clock(), lambda: list(jobs.items()), notify=notify, verify_s=0.01), said


async def test_a_crashed_loop_is_restarted_silently(db) -> None:  # type: ignore[no-untyped-def]
    inbox = Loop()
    inbox.start()
    w, said = make(db, {"inbox": inbox})
    assert await w.tick() == []  # running: nothing to do
    await inbox.crash()
    out = await w.tick()
    assert [r["what"] for r in out] == ["restarted"] and "ConnectionError: gmail reset" in out[0]["why"]
    assert inbox.starts == 2 and not inbox._task.done() and said == []
    assert w.history()[0]["job"] == "inbox"
    inbox._task.cancel()


async def test_one_that_dies_again_or_wont_start_is_reported_once(db) -> None:  # type: ignore[no-untyped-def]
    flaky, broken = Loop(dies_on_start=True), Loop(start_raises=True)
    w, said = make(db, {"headsup": flaky, "rewind": broken})
    await flaky.crash()
    await broken.crash()
    out = await w.tick()
    assert sorted(r["what"] for r in out) == ["died again", "restart failed"]
    assert len(said) == 2 and any("died again: ValueError: bad row" in s for s in said)
    assert await w.tick() == [] and len(said) == 2  # given up: never repeated


async def test_three_crashes_in_an_hour_stops_the_restarts(db) -> None:  # type: ignore[no-untyped-def]
    loop = Loop()
    w, said = make(db, {"packages": loop})
    for _ in range(GIVE_UP - 1):
        await loop.crash()
        assert (await w.tick())[0]["what"] == "restarted"
    await loop.crash()
    out = await w.tick()
    assert out[0]["what"] == "gave up" and len(said) == 1 and "crashed 3 times in the last hour" in said[0]
    assert loop.starts == GIVE_UP - 1


async def test_lock_watchers_and_clean_endings_are_left_alone(db) -> None:  # type: ignore[no-untyped-def]
    lock, done, off = Loop(), Loop(), Loop()
    await lock.crash()

    async def fine() -> None:
        return None

    done._task = asyncio.get_running_loop().create_task(fine())
    off.start()
    off._task.cancel()
    await asyncio.sleep(0.01)
    w, said = make(db, {"lockpin": lock, "briefing": done, "vitals": off})
    out = await w.tick()
    assert [(r["job"], r["what"]) for r in out] == [("lockpin", "left for the user")]
    assert lock.starts == 0 and done.starts == 0 and off.starts == 1 and "near the locks" in said[0]


async def test_app_wires_the_watchdog(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await app.start()
    order: list[str] = []
    for name in ("watchdog", "reminders"):
        service = getattr(app, name)

        async def stop(name=name, real=service.stop) -> None:  # type: ignore[no-untyped-def]
            order.append(name)
            await real()

        service.stop = stop
    await app.stop()
    # the watchdog goes first, so nothing being stopped gets restarted
    assert order == ["watchdog", "reminders"]
