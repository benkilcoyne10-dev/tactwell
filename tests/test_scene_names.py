"""Named light scenes by voice or chat: reading mode, and saving a scene from what the lights are doing now.
Home Assistant is mocked: the service calls are collected, nothing is sent. The entities are made up."""
from __future__ import annotations

import json
from typing import Any

import pytest

from basil.cos.scenes import MOODS, SAVED_KEY, Scenes, as_now, parse
from basil.hal.homeassistant import KELVIN, HomeAssistantHome

MAP = {"rooms": {"living_room": {"light": "light.test_lamp"}, "kitchen": {"light": "light.test_ceiling"},
                 "hall": {"motion": "binary_sensor.test_hall"}},
       "locks": {"front": "lock.test_front"}}


def bulb(on: bool, pct: int = 0, kelvin: int | None = None) -> dict[str, Any]:
    attrs: dict[str, Any] = {"brightness": round(pct * 255 / 100)} if on else {}
    if on and kelvin:
        attrs.update(color_mode="color_temp", color_temp_kelvin=kelvin)
    return {"state": "on" if on else "off", "attributes": attrs}


@pytest.fixture
def house(bus, db, monkeypatch):  # type: ignore[no-untyped-def]
    ha = HomeAssistantHome(bus, "http://ha.test", "token", MAP)
    ha.stale = False
    ha.states = {"light.test_lamp": bulb(False), "light.test_ceiling": bulb(False),
                 "lock.test_front": {"state": "locked", "attributes": {}}}
    sent: list[tuple[str, str, dict[str, Any]]] = []

    async def call_service(domain: str, service: str, data: dict[str, Any]) -> None:
        sent.append((domain, service, data))

    monkeypatch.setattr(ha, "call_service", call_service)
    return Scenes(db, ha), ha, sent


# ------------------------------------------------------------------ reading mode
def test_reading_mode_is_a_warm_35() -> None:
    assert MOODS["reading"] == (35, "warm") and KELVIN["warm"] == 2700


def test_the_sentence_the_user_said_is_understood() -> None:
    assert parse("Turn on reading mode in the living room") == ("reading", "living")
    assert parse("Hey Basil, turn on reading mode in the living room, please.") == ("reading", "living")
    assert parse("switch on the reading lights in the living room") == ("reading", "living")
    assert parse("turn on reading mode") == ("reading", "") and parse("reading mode") == ("reading", "")
    assert parse("turn on party mode") == ("party", "") and parse("turn on movie night") == ("movie night", "")
    # ...and "turn on" one word with no "mode" or "lights" is still not a scene: a film, the TV, plain lights
    for said in ("put on a movie", "turn on the tv", "turn on work", "turn on the lights", "turn on the kitchen lights",
                 "put on some music", "turn on do not disturb mode"):
        assert parse(said) is None, said


async def test_reading_mode_in_the_living_room_sets_that_one_light(house) -> None:  # type: ignore[no-untyped-def]
    scenes, _, sent = house
    said = await scenes.answer("Turn on reading mode in the living room", "voice")
    assert sent == [("light", "turn_on", {"entity_id": "light.test_lamp", "brightness_pct": 35,
                                          "color_temp_kelvin": 2700})]
    assert said.startswith("Reading: living room at 35% warm.")


@pytest.mark.parametrize("said", ["reading mode", "turn on reading mode", "Basil, reading lights"])
async def test_reading_mode_with_no_room_named_is_the_living_room_not_the_house(house, said: str) -> None:  # type: ignore[no-untyped-def]
    scenes, _, sent = house
    await scenes.answer(said, "chat")
    assert [d["entity_id"] for _, _, d in sent] == ["light.test_lamp"]


async def test_reading_for_the_whole_house_is_still_there_when_asked(house) -> None:  # type: ignore[no-untyped-def]
    scenes, _, sent = house
    await scenes.answer("set the house to reading", "voice")
    assert sorted(d["entity_id"] for _, _, d in sent) == ["light.test_ceiling", "light.test_lamp"]
    assert all(s == "turn_on" and dom == "light" for dom, s, _ in sent)  # lights only, never the lock


# ------------------------------------------------------------------ saving what the lights are doing now
async def test_save_the_lights_keeps_what_is_on_now_and_replays_it(house) -> None:  # type: ignore[no-untyped-def]
    scenes, ha, sent = house
    ha.states["light.test_lamp"] = bulb(True, 35, 2400)  # the user set it themselves: no scene came first
    assert await scenes.answer("Save the lights as wind down", "voice") == 'Saved as "wind down". Say "wind down" any time.'
    assert sent == []  # saving sends nothing
    assert scenes.saved() == {"wind down": [{"room": "living_room", "on": True, "brightness": 35, "color": "2400K"}]}
    ha.states["light.test_lamp"] = bulb(True, 100, 6500)
    for said in ("wind down", "turn on wind down"):
        sent.clear()
        assert (await scenes.answer(said, "chat")).startswith("Wind down: 1 light set.")
        assert sent == [("light", "turn_on", {"entity_id": "light.test_lamp", "brightness_pct": 35,
                                              "color_temp_kelvin": 2400})]  # his exact warmth, not a rounded "warm"


async def test_save_that_after_a_scene_keeps_the_level_he_changed_it_to(house) -> None:  # type: ignore[no-untyped-def]
    scenes, ha, sent = house
    await scenes.answer("make the living room cozy", "voice")
    ha.states["light.test_lamp"] = bulb(True, 50, 2700)     # "a bit brighter", by hand or through Basil
    ha.states["light.test_ceiling"] = bulb(True, 80, 4000)  # another room that happens to be on isn't part of it
    await scenes.answer("save that as late reading", "voice")
    assert scenes.saved()["late reading"] == [{"room": "living_room", "on": True, "brightness": 50, "color": "2700K"}]


async def test_one_room_can_be_saved_by_name_lights_off_included(house) -> None:  # type: ignore[no-untyped-def]
    scenes, ha, sent = house
    ha.states["light.test_lamp"] = bulb(True, 60, 3000)
    await scenes.answer("save the kitchen lights as kitchen dark", "voice")
    assert scenes.saved()["kitchen dark"] == [{"room": "kitchen", "on": False, "brightness": None, "color": None}]
    sent.clear()
    await scenes.answer("kitchen dark", "voice")
    assert sent == [("light", "turn_off", {"entity_id": "light.test_ceiling"})]
    assert await scenes.answer("save the attic lights as attic", "voice") == "I don't know a room called attic."


async def test_nothing_on_means_nothing_to_save(house) -> None:  # type: ignore[no-untyped-def]
    scenes, _, sent = house
    assert await scenes.answer("save this lighting as empty", "voice") == "No lights are on, so there's nothing to save."
    assert scenes.saved() == {} and sent == []


@pytest.mark.parametrize("said", ["remember this as my locker code", "save that as a win", "keep the lights as they are",
                                  "save the lights as they are now", "remember that as important"])
async def test_sentences_that_dont_name_a_scene_go_on_to_basil(house, said: str) -> None:  # type: ignore[no-untyped-def]
    scenes, ha, sent = house
    ha.states["light.test_lamp"] = bulb(True, 35, 2700)
    assert await scenes.answer(said, "voice") is None
    assert scenes.saved() == {} and sent == []


async def test_only_a_person_saves_or_sets_a_scene(house) -> None:  # type: ignore[no-untyped-def]
    scenes, ha, sent = house
    ha.states["light.test_lamp"] = bulb(True, 35, 2700)
    for said in ("save the lights as theirs", "turn on reading mode in the living room"):
        assert await scenes.answer(said, "autonomous") is None
    assert scenes.saved() == {} and sent == []


def test_a_saved_step_is_only_ever_a_light_setting() -> None:
    rooms = {"den": {"light": {"on": True, "brightness": 0, "color": "white"}},        # a plain on/off bulb
             "porch": {"light": {}},                                                     # the house couldn't say
             "study": {"light": {"on": True, "brightness": 40, "color": "warm", "kelvin": 2400}, "lock": "unlock"}}
    kept = {"porch": {"room": "porch", "on": True, "brightness": 20, "color": "warm"}}
    steps = as_now(rooms, ["den", "porch", "study", "nowhere"], kept)
    assert steps == [{"room": "den", "on": True, "brightness": None, "color": "white"},  # never "brightness 0" (off)
                     kept["porch"],
                     {"room": "study", "on": True, "brightness": 40, "color": "2400K"}]
    assert all(set(s) == {"room", "on", "brightness", "color"} for s in steps)


async def test_saved_scenes_are_kept_in_basils_own_settings(house, db) -> None:  # type: ignore[no-untyped-def]
    scenes, ha, _ = house
    ha.states["light.test_lamp"] = bulb(True, 35, 2700)
    await scenes.answer("save this scene as reading nook", "chat")
    assert json.loads(db.get_setting(SAVED_KEY))["reading nook"][0]["room"] == "living_room"
    assert Scenes(db, ha).saved() == scenes.saved()  # still there after a restart


async def test_by_chat_through_the_whole_app_on_the_simulator(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        home = basil.hardware.home
        before = await home.get_state()
        if "living_room" not in before["rooms"]:
            return
        said = await basil.chat("Turn on reading mode in the living room", session="zz-test-reading", source="chat")
        assert said.get("protocol") and "35% warm" in said["text"]
        after = await home.get_state()
        assert {k: after["rooms"]["living_room"]["light"][k] for k in ("on", "brightness", "color")} == {
            "on": True, "brightness": 35, "color": "warm"}
        others = [r for r in after["rooms"] if r != "living_room"]
        assert all(after["rooms"][r].get("light") == before["rooms"][r].get("light") for r in others)
        assert after.get("locks") == before.get("locks")
        await home.set_light("living_room", brightness=60, color="white")
        said = await basil.chat("save the living room lights as bright read", session="zz-test-reading", source="chat")
        assert said["text"].startswith('Saved as "bright read".')
        await home.set_light("living_room", on=False)
        await basil.chat("bright read", session="zz-test-reading", source="chat")
        light = (await home.get_state())["rooms"]["living_room"]["light"]
        assert light["on"] and light["brightness"] == 60 and light["color"] == "white"
    finally:
        await basil.stop()
