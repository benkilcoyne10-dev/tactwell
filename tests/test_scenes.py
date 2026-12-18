"""Describe a scene: the words-to-lights mapping, the safety filter (lights only), saved scenes and the simulator
note. A mock home that fails loudly if anything but a light is touched."""
from __future__ import annotations

from typing import Any

from basil.cos.scenes import Scenes, parse, plan, safe
from basil.db import Database


class Home:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def get_state(self) -> dict:
        return {"rooms": {"living_room": {"name": "Living room", "light": {}},
                          "kitchen": {"name": "Kitchen", "light": {}}},
                "locks": {"front": "LOCKED"}, "garage": "CLOSED"}

    async def light_ids(self) -> list:
        return ["living_room", "kitchen"]

    async def set_light(self, room: str, on: Any = None, brightness: Any = None, color: Any = None,
                        source: str = "user") -> dict:
        self.calls.append({"room": room, "on": on, "brightness": brightness, "color": color})
        return {}

    def __getattr__(self, name: str) -> Any:  # set_lock, set_garage, disarm...: never
        raise AssertionError(f"a scene touched {name}")


def test_parse() -> None:
    assert parse("Basil, make the living room cozy") == ("cozy", "living")
    assert parse("bright for cleaning") == ("bright for cleaning", "")
    assert parse("movie night in the kitchen") == ("movie night", "kitchen")
    assert parse("set the house to reading") == ("reading", "house")
    assert parse("unlock the front door") is None and parse("what's cozy about winter") is None
    assert parse("make the living room evening") == ("evening", "living")
    assert parse("workout mode") == ("workout", "") and parse("set the lights to evening") == ("evening", "")
    assert parse("set the gym to focus") == ("focus", "gym")


async def test_everyday_words_are_not_scenes(tmp_path) -> None:  # type: ignore[no-untyped-def]
    home = Home()
    scenes = Scenes(Database(tmp_path / "s.db"), home)
    for said in ("evening", "workout", "get my workout", "set an alarm for evening", "set up my workout"):
        assert await scenes.answer(said, "voice") is None, said
    assert home.calls == []


def test_plan_and_safety_filter() -> None:
    rooms = {"living_room": {"name": "Living room", "light": {}}, "kitchen": {"name": "Kitchen", "light": {}},
             "garage": {"name": "Garage"}}  # no light: never in a scene
    assert plan("cozy", "living", rooms) == [{"room": "living_room", "on": True, "brightness": 35, "color": "warm"}]
    assert [s["room"] for s in plan("bright", "", rooms)] == ["living_room", "kitchen"]
    assert plan("off", "kitchen", rooms) == [{"room": "kitchen", "on": False, "brightness": None, "color": None}]
    dirty = [{"room": "front", "lock": "unlock", "on": True, "brightness": 500}, {"garage": "open"}, "unlock"]
    assert safe(dirty) == [{"room": "front", "on": True, "brightness": 100, "color": None}]  # only light keys


async def test_apply_save_and_replay(tmp_path) -> None:  # type: ignore[no-untyped-def]
    home = Home()
    scenes = Scenes(Database(tmp_path / "s.db"), home, simulated=True)
    said = await scenes.answer("make the living room cozy", "voice")
    assert said.startswith("Cozy: living room at 35% warm.") and "simulator" in said
    assert home.calls == [{"room": "living_room", "on": True, "brightness": 35, "color": "warm"}]
    assert (await scenes.answer("save that as reading nook", "voice")) == ("Saved as \"reading nook\". Say "
                                                                           "\"reading nook\" any time.")
    home.calls.clear()
    assert (await scenes.answer("reading nook", "chat")).startswith("Reading nook: 1 light set.")
    assert home.calls[0]["brightness"] == 35
    assert await scenes.answer("make the attic lights cozy", "voice") == "I don't know a room called attic."
    assert await scenes.answer("make the living room cozy", "autonomous") is None  # only a person
    assert await scenes.answer("what's the weather", "voice") is None


async def test_wired_into_the_app(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        if basil.hardware.home is None:
            return
        state = await basil.hardware.home.get_state()
        room = next(iter(state.get("rooms") or {}), None)
        if room is None:
            return
        said = await basil.chat(f"make the {room.replace('_', ' ')} cozy", session="zz-test-scene", source="chat")
        assert said.get("protocol") and "35% warm" in said["text"]
        after = await basil.hardware.home.get_state()
        assert after["rooms"][room]["light"]["brightness"] == 35 and after.get("locks") == state.get("locks")
    finally:
        await basil.stop()


async def test_a_lone_word_never_sets_the_whole_house(tmp_path) -> None:  # type: ignore[no-untyped-def]
    home = Home()
    scenes = Scenes(Database(tmp_path / "lone.db"), home)
    for said in ("work", "off", "dinner", "chill", "party", "dark", "reading", "cozy", "turn off", "set dim"):
        assert parse(said) is None and await scenes.answer(said, "voice") is None, said
    assert home.calls == []
    for said in ("movie night", "reading mode", "party lights", "turn the lights off", "make the kitchen cozy"):
        assert parse(said) is not None or said == "turn the lights off", said
    assert parse("movie night") == ("movie night", "") and parse("cozy mode") == ("cozy", "")


async def test_sentences_that_are_not_about_lights_go_on_to_basil(tmp_path) -> None:  # type: ignore[no-untyped-def]
    home = Home()
    scenes = Scenes(Database(tmp_path / "other.db"), home)
    for said in ("set a reminder for work", "make a reservation for dinner", "turn the tv off",
                 "get ready for work", "turn driving mode off", "make the attic cozy"):
        assert await scenes.answer(said, "voice") is None, said
    assert home.calls == []
    assert await scenes.answer("turn the attic lights off", "voice") == "I don't know a room called attic."
