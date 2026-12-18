"""The house rules are about time, so they re-check on a timer: a quiet house sends no events."""
from __future__ import annotations

import asyncio
from datetime import datetime

from basil.autonomy.rules import AnomalyRules
from tests.conftest import CHICAGO, Recorder
from tests.support_autonomy import FakeHome


async def _until(check) -> None:  # type: ignore[no-untyped-def]
    async with asyncio.timeout(2):
        while not check():
            await asyncio.sleep(0.01)


async def test_quiet_house_is_rechecked_and_a_failed_read_does_not_end_it(bus, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(datetime(2026, 11, 26, 23, 30, tzinfo=CHICAGO))
    home = FakeHome(clock)
    reads = []

    async def get_state():  # type: ignore[no-untyped-def]
        reads.append(1)
        if len(reads) == 1:
            raise RuntimeError("Home Assistant rejected the token")
        return home.state

    home.get_state = get_state  # type: ignore[method-assign]
    home.state["locks"]["back"]["locked"] = False
    rules = AnomalyRules(bus, clock, home)
    rec = Recorder(bus, "anomaly.detected")
    rules.start(every_s=0.01)
    try:
        await _until(lambda: len(reads) >= 4)  # no event was published
        await bus.drain()
        assert [a["key"] for a in rec.of("anomaly.detected")] == ["unlocked_night:back"]  # once, not every check
    finally:
        rules.stop()
    await asyncio.sleep(0.02)
    stopped_at = len(reads)
    await asyncio.sleep(0.05)
    assert len(reads) == stopped_at


async def test_no_timer_unless_asked(bus, clock) -> None:  # type: ignore[no-untyped-def]
    rules = AnomalyRules(bus, clock, FakeHome(clock))
    before = asyncio.all_tasks()
    rules.start()
    assert asyncio.all_tasks() == before
    rules.stop()


async def test_a_door_left_open_is_said_once_until_it_closes(bus, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(datetime(2026, 12, 4, 14, 0, tzinfo=CHICAGO))
    home = FakeHome(clock)
    opened = clock.now().timestamp() - 5 * 60
    home.state["doors"] = {"front": {"name": "Front door", "open": True, "changed_at": opened}}
    rules = AnomalyRules(bus, clock, home)
    assert [a for a in await rules.check_state() if a["key"].startswith("door_open:")] == []  # 5 minutes is a trip to the car
    home.state["doors"]["front"]["changed_at"] = opened - 10 * 60
    said = [a for a in await rules.check_state() if a["key"].startswith("door_open:")]
    assert [a["text"] for a in said] == ["The front door has been open 15 minutes."] and said[0]["action"] is None
    rules.mute("door_open:front")
    home.state["doors"]["front"]["open"] = False
    await rules.check_state()  # closing it clears the mute
    assert "door_open:front" not in rules._muted
    rules.door_open_minutes = 0
    home.state["doors"]["front"]["open"] = True
    assert [a for a in await rules.check_state() if a["key"].startswith("door_open:")] == []
