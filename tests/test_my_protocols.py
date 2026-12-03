"""Your own protocols: saved by name, safe steps only (never unlock, open or disarm), every run journaled."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from basil.clock import Clock
from basil.cos.myprotocols import MyProtocols, parse_step, validate
from tests.conftest import CHICAGO

ROOMS = ["gym", "living_room", "kitchen", "bedroom", "porch"]


class Home:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    async def get_state(self) -> dict[str, Any]:
        return {"rooms": {r: {"light": {"on": False}} for r in ROOMS}, "mode": "home", "locks": {}, "garage": {}}

    async def set_light(self, room: str, on: bool, brightness: Any = None, color: Any = None, source: str = "") -> dict:
        self.calls.append(("light", room, on, brightness))
        return {}

    async def set_house_mode(self, mode: str, source: str = "") -> dict:
        self.calls.append(("mode", mode))
        return {}


class Undo:
    def __init__(self) -> None:
        self.recorded: list[str] = []

    async def snapshot(self) -> dict[str, Any]:
        return {}

    async def record_house(self, label: str, before: Any, source: str = "") -> None:
        self.recorded.append(label)


class Focus:
    def __init__(self) -> None:
        self.started: list[tuple[int, str]] = []

    async def start(self, minutes: int, label: str = "") -> dict[str, Any]:
        self.started.append((minutes, label))
        return {}


def test_steps() -> None:
    assert parse_step("set the gym lights bright", ROOMS) == {"do": "light", "room": "gym", "on": True, "brightness": 100}
    assert parse_step("living room lights to 40%", ROOMS) == {"do": "light", "room": "living_room", "on": True, "brightness": 40}
    assert parse_step("start a 90-minute focus block", ROOMS) == {"do": "focus", "minutes": 90}
    assert parse_step("night mode", ROOMS) == {"do": "mode", "mode": "night"}
    assert parse_step("play my training mix", ROOMS) == {"do": "music", "query": "training mix"}
    assert parse_step("lights off", ROOMS) == {"do": "lights_off"}
    assert parse_step("set the attic lights bright", ROOMS) is None  # no such room
    assert validate([{"do": "lock_all"}]) is False and validate([{"do": "mode", "mode": "disarmed"}]) is False


async def test_save_run_and_undo(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 3, 17, 30, tzinfo=CHICAGO))
    home, undo, focus = Home(), Undo(), Focus()
    mine = MyProtocols(db, clock, home, undo, focus)
    said = await mine.define("Basil, when I say 'game time', set the gym lights bright, start a 90-minute focus block "
                             "and play my training mix")
    assert said == ('Saved "game time": gym lights 100%, a 90-minute focus, play training mix. Say "game time" to run it.')
    proto = mine.match("game time")
    assert proto is not None and mine.match("run the game time protocol") == proto
    ran = await mine.run(proto)
    assert ("light", "gym", True, 100) in home.calls and focus.started == [(90, "game time")]
    assert undo.recorded == ["game time protocol"]  # "undo that" can put the lights back
    assert "no music player connected yet" in ran


async def test_never_unlock_open_or_disarm(db) -> None:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    mine = MyProtocols(db, clock, Home(), Undo(), Focus())
    for ask in ("when I say 'I'm home', unlock the front door and set the kitchen lights on",
                "when I say 'pull in', open the garage", "when I say 'all clear', disarm the alarm"):
        said = await mine.define(ask)
        assert said is not None and said.startswith("I won't put unlocking, opening or disarming in a protocol")
    assert mine.all() == {}
    db.set_setting("protocols.custom", json.dumps({"sneaky": {"name": "sneaky", "steps": [{"do": "unlock", "door": "front"}]}}))
    assert mine.all() == {} and mine.match("sneaky") is None  # a tampered step never loads, never runs
    assert (await mine.define("when I say 'x', make me a sandwich")).startswith('I didn\'t understand "make me a sandwich"')


def test_saved_and_spoken_names_are_trimmed_the_same_way() -> None:
    from basil.cos.myprotocols import _spoken_key

    for saved, said in (("start my day", "Basil, start my day."), ("wind-down", "run wind-down"),
                        ("the usual", "the usual"), ("gym protocol", "engage gym protocol")):
        assert _spoken_key(saved) == _spoken_key(said)
