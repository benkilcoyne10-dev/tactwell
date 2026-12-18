"""D27-7: "in here" is the room that heard it; "in there" is the room said a turn ago, which only the model knows."""
import pytest

from basil.cos.hold import ASKED_ROOM
from basil.events import EventBus
from basil.hal.simulator import SimulatedHome
from tests.test_instant import make


async def lights(home) -> dict:  # type: ignore[no-untyped-def]
    return {k: v["light"]["on"] for k, v in (await home.get_state())["rooms"].items()}


@pytest.mark.parametrize("said", ["turn on the light in here", "turn the lights on in here", "lights on in this room"])
async def test_in_here_is_the_room_that_heard_it(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    home = SimulatedHome(EventBus(), clock)
    inst, *_ = make(db, clock, home, mode="simulator")
    before = await lights(home)
    token = ASKED_ROOM.set("kitchen")
    try:
        reply = await inst.answer(said, person=True)
    finally:
        ASKED_ROOM.reset(token)
    assert reply is not None and reply.startswith("Lights on: kitchen"), reply
    after = await lights(home)
    assert after == {**before, "kitchen": True}


async def test_in_here_with_no_room_known_asks(db, clock) -> None:  # type: ignore[no-untyped-def]
    home = SimulatedHome(EventBus(), clock)
    inst, *_ = make(db, clock, home, mode="simulator")
    before = await lights(home)
    reply = await inst.answer("turn on the light in here", person=True)
    assert reply is not None and reply.startswith("Which room:") and reply.endswith("?"), reply
    assert await lights(home) == before


@pytest.mark.parametrize("said", ["turn the light on in there", "turn off the lights in there",
                                  "turn on the light in that room"])
async def test_in_there_is_left_to_the_model(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    home = SimulatedHome(EventBus(), clock)
    inst, *_ = make(db, clock, home, mode="simulator")
    before = await lights(home)
    assert await inst.answer(said, person=True) is None
    assert await lights(home) == before
