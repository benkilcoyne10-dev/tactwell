"""D27-7: a room the house doesn't have asks which room, from the rooms with a light, and switches nothing."""
import pytest

from basil.events import EventBus
from basil.hal.simulator import SimulatedHome
from tests.test_instant import make


async def lights(home) -> dict:  # type: ignore[no-untyped-def]
    return {k: v["light"]["on"] for k, v in (await home.get_state())["rooms"].items()}


@pytest.mark.parametrize("said", ["turn on the attic light", "turn on the kitchenette light", "pantry light on"])
async def test_an_unknown_room_asks_which(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    home = SimulatedHome(EventBus(), clock)
    inst, *_ = make(db, clock, home, mode="simulator")
    before = await lights(home)
    reply = await inst.answer(said, person=True) or ""
    assert reply.startswith("I don't know a room called ") and reply.endswith("?"), reply
    assert "Which room: " in reply and "kitchen" in reply.split("Which room: ")[1], reply
    assert await lights(home) == before


class NoLights(SimulatedHome):
    async def light_ids(self) -> list[str]:
        return []


async def test_with_no_lights_set_up_it_does_not_offer_rooms(db, clock) -> None:  # type: ignore[no-untyped-def]
    home = NoLights(EventBus(), clock)
    inst, *_ = make(db, clock, home, mode="simulator")
    assert await inst.answer("turn on the attic light", person=True) == "I don't know a room called attic."
