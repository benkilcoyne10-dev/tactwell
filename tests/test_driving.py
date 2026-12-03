"""Driving mode: "I'm driving" keeps Basil short and spoken until the user's parked, home, or three hours pass."""
from __future__ import annotations

from types import SimpleNamespace

from basil.cos.driving import LIMIT_S, DrivingMode


async def test_on_and_off_by_voice_only_for_owner(db, bus, recorder) -> None:  # type: ignore[no-untyped-def]
    d = DrivingMode(db, bus)
    assert await d.instant("I'm driving", False) is None  # a background turn can't put the user in the truck
    assert not d.active
    assert await d.instant("I'm driving", True) == ("Driving mode on. I'll keep it short.", "driving_on")
    assert d.active and recorder.of("driving.changed")
    assert await d.instant("what's the weather", True) is None
    assert (await d.set(False, "autonomous"))["ok"] is False and d.active
    assert await d.instant("I'm parked", True) == ("Driving mode off.", "driving_off")
    assert not d.active
    assert await d.instant("driving mode off", True) == ("Driving mode was already off.", "driving_off")
    for phrase in ("driving mode", "I'm in the truck", "heading out in the truck", "I'm on the road"):
        await d.set(False, "voice")
        assert (await d.instant(phrase, True))[1] == "driving_on", phrase


async def test_it_ends_by_itself_and_on_getting_home(db, bus) -> None:  # type: ignore[no-untyped-def]
    now = [1_000_000.0]
    d = DrivingMode(db, bus, time_fn=lambda: now[0])
    await d.set(True, "hud")
    now[0] += LIMIT_S - 60
    assert d.active
    now[0] += 120
    assert not d.active and d.status() == {"active": False, "since": None}
    await d.set(True, "voice")
    await d.on_presence(SimpleNamespace(data={"state": "away"}))
    assert d.active
    await d.on_presence(SimpleNamespace(data={"state": "home"}))
    assert not d.active


async def test_the_brain_hears_it_every_turn(db) -> None:  # type: ignore[no-untyped-def]
    d = DrivingMode(db)
    await d.set(True, "voice")
    line = d.context_line()
    assert "DRIVING" in line and "short spoken sentences" in line and "No lists" in line and "Today" in line
