""""Turn it off" with no device just named: "it" is never a room, not even the "it" inside "kitchen" or "sitting room"
(a 0.2.0 report: the kitchen switched off). It asks, or uses the room that heard it; it never guesses a room."""
from __future__ import annotations

from typing import Any

import pytest
from aiohttp.test_utils import TestServer

from basil.events import EventBus
from basil.hal import readback
from basil.hal.homeassistant import HomeAssistantHome
from tests.test_d24_6_confirm_device_state import MAP as D24_MAP, House, instant

MAP = {**D24_MAP, "rooms": {"kitchen": {"light": "light.kitchen_ceiling"},
                            "sitting_room": {"light": "light.floor_lamp"},
                            "office": {"light": "light.table_lamp"}}}


@pytest.fixture
async def ha():  # type: ignore[no-untyped-def]
    house = House()
    server = TestServer(house.app, host="127.0.0.1")
    await server.start_server()
    home = HomeAssistantHome(EventBus(), str(server.make_url("")).rstrip("/"), "not-a-real-key", MAP)
    await home.refresh()
    yield house, home
    await home.stop()
    await server.close()


@pytest.mark.parametrize("said", ["turn it off", "turn it on", "switch it off", "shut it off", "turn that off",
                                  "turn them off", "turn it off please"])
@pytest.mark.parametrize("confirm", [False, True])
async def test_it_never_switches_a_room_whose_name_holds_it(db, clock, ha, said: str,  # type: ignore[no-untyped-def]
                                                           confirm: bool) -> None:
    house, home = ha
    inst = instant(db, clock, home, confirm)
    reply = await inst.answer(said, True)
    touched = house.touched()
    assert "light.kitchen_ceiling" not in touched and "light.floor_lamp" not in touched, (said, reply)
    assert reply is None or "kitchen" not in (reply or "").split(":")[0].lower(), reply


async def test_it_uses_the_room_that_heard_it(db, clock, ha) -> None:  # type: ignore[no-untyped-def]
    house, home = ha
    inst = instant(db, clock, home, True)
    from basil.cos.hold import ASKED_ROOM

    token = ASKED_ROOM.set("office")
    try:
        reply = await inst.answer("turn it off", True)
    finally:
        ASKED_ROOM.reset(token)
    assert reply is None or "office" in reply.lower() or "?" in reply, reply
    assert "light.kitchen_ceiling" not in house.touched() and "light.floor_lamp" not in house.touched()


def test_the_room_picker_never_reads_it_as_a_room() -> None:
    rooms: dict[str, Any] = {"kitchen": {"light": {}}, "sitting_room": {"light": {}}, "office": {"light": {}}}
    for said in ("it", "that", "them"):
        pick = readback.pick_light_room(None, said, f"turn {said} off", rooms, list(rooms))
        assert pick.rooms == [] and "Which room" in pick.ask


@pytest.mark.parametrize("said", ["it", "that", "them", "its"])
async def test_the_light_tool_never_reads_it_as_kitchen(said: str) -> None:
    """The model's set_light(room="it"): the tool's room lookup asks or fails, and never lands on "kitchen"."""
    from basil.tools.house import spoken_key

    class Home:
        async def get_state(self) -> dict[str, Any]:
            return {"switches": {}}

        async def room_ids(self) -> list[str]:
            return ["kitchen", "sitting_room", "office"]

    try:
        key = await spoken_key(Home(), said, "light", "voice")
    except ValueError as exc:
        assert "Nothing was switched" in str(exc)
    else:
        assert key == said  # left as said: the house then says there's no such room
