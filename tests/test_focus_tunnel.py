"""Focus tunnel: parking a thought mid-block, the state the HUD reads, and the hand-off to the brain dump when the
block ends. Fresh database, no model."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from basil.cos.focus import MAX_PARKED, FocusMode
from basil.db import Database


class Clock:
    def __init__(self) -> None:
        self.t = datetime(2026, 11, 28, 14, 0, tzinfo=timezone.utc)

    def now(self) -> datetime:
        return self.t


async def test_park_and_release(tmp_path) -> None:  # type: ignore[no-untyped-def]
    clock = Clock()
    focus = FocusMode(Database(tmp_path / "f.db"), clock)
    filed: list[list[str]] = []

    async def on_parked(thoughts: list[str]) -> None:
        filed.append(thoughts)

    focus.on_parked = on_parked
    with pytest.raises(ValueError):
        await focus.park("call the clerk")  # no block running
    await focus.start(25, "application papers")
    assert focus.status()["parked"] == 0
    assert (await focus.park("  call the clerk   about notary ")) == {"parked": 1}
    await focus.park("remind me to buy stamps tomorrow")
    st = focus.status()
    assert st["active"] and st["parked"] == 2 and st["label"] == "application papers"
    with pytest.raises(ValueError):
        await focus.park("   ")
    out = await focus.stop()
    assert out["parked"] == ["call the clerk about notary", "remind me to buy stamps tomorrow"]
    assert filed == [out["parked"]] and focus.parked() == []


async def test_released_when_the_block_runs_out_and_never_lost(tmp_path) -> None:  # type: ignore[no-untyped-def]
    clock = Clock()
    focus = FocusMode(Database(tmp_path / "f.db"), clock)

    async def broken(thoughts: list[str]) -> None:
        raise RuntimeError("brain dump down")

    focus.on_parked = broken
    await focus.start(10)
    await focus.park("email Dana")
    clock.t += timedelta(minutes=11)
    assert not focus.status()["active"]
    await focus.stop(early=False)
    assert [r["text"] for r in focus.parked()] == ["email Dana"]  # filing failed: kept, not dropped


async def test_cap(tmp_path) -> None:  # type: ignore[no-untyped-def]
    focus = FocusMode(Database(tmp_path / "f.db"), Clock())
    await focus.start(30)
    for i in range(MAX_PARKED):
        await focus.park(f"thought {i}")
    with pytest.raises(ValueError):
        await focus.park("one too many")


async def test_wired_into_the_app(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        await basil.focus.start(25, "ENGL outline")
        await basil.focus.park("I need to renew the domain")
        out = await basil.focus.stop()
        assert out["parked"] == ["I need to renew the domain"]
        assert any("renew the domain" in l["what"].lower() for l in basil.loops.list("open"))  # filed as a task
        assert basil.focus.parked() == [] and basil.focus.status() == {"active": False}
    finally:
        await basil.stop()
