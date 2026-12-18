"""D27-3: a request that names one clear device and room acts; it doesn't ask or refuse."""
import pytest

from basil.events import EventBus
from basil.hal.simulator import SimulatedHome
from tests.test_instant import make


async def test_a_room_then_more_words_for_its_light_acts(db, clock) -> None:  # type: ignore[no-untyped-def]
    home = SimulatedHome(EventBus(), clock)
    inst, *_ = make(db, clock, home, mode="simulator")
    reply = await inst.answer("kitchen ceiling light on", person=True)
    assert reply is not None and reply.startswith("Lights on: kitchen"), reply
    assert (await home.get_state())["rooms"]["kitchen"]["light"]["on"] is True
    reply = await inst.answer("turn off the bedroom reading light", person=True)
    assert reply is not None and "bedroom" in reply.lower() and "don't know" not in reply, reply


@pytest.mark.parametrize("said", ["turn on the kitchen or the porch light", "turn on the kitchen and porch light",
                                  "turn on the dungeon lights", "turn on the ceiling light"])
async def test_two_rooms_or_no_room_never_guess(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    home = SimulatedHome(EventBus(), clock)
    inst, *_ = make(db, clock, home, mode="simulator")
    before = {k: v["light"]["on"] for k, v in (await home.get_state())["rooms"].items()}
    reply = await inst.answer(said, person=True)
    after = {k: v["light"]["on"] for k, v in (await home.get_state())["rooms"].items()}
    assert after == before and (reply is None or "don't know" in reply), reply


class MapHome(SimulatedHome):
    """The simulator with a Home Assistant style map: the living room has three lamps."""
    map = {"rooms": {"living_room": {"light": ["light.a", "light.b", "light.c"]}, "kitchen": {"light": "light.k"}}}


async def test_a_room_with_several_lamps_is_not_guessed(db, clock) -> None:  # type: ignore[no-untyped-def]
    home = MapHome(EventBus(), clock)
    inst, *_ = make(db, clock, home, mode="simulator")
    reply = await inst.answer("turn on the living room floor light", person=True)
    assert (reply or "").startswith("I don't know a room called living room floor."), reply
    assert (await home.get_state())["rooms"]["living_room"]["light"]["on"] is False
    reply = await inst.answer("turn on the kitchen ceiling light", person=True)
    assert reply is not None and reply.startswith("Lights on: kitchen"), reply
