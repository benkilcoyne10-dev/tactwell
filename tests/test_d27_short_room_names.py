"""D27-7: "hall" is the hallway and "bath" the bathroom; a room name inside a longer word is never a match."""
import pytest

from basil.events import EventBus
from basil.hal.simulator import SimulatedHome
from tests.test_instant import make


class BigHome(SimulatedHome):
    """The simulator with a hallway and a bathroom added."""

    def reset(self) -> None:
        super().reset()
        for key, name in (("hallway", "Hallway"), ("bathroom", "Bathroom")):
            self.rooms[key] = {"name": name, "light": {"on": False, "brightness": 80, "color": "warm"},
                               "motion": False, "last_motion": None}


async def lights(home) -> dict:  # type: ignore[no-untyped-def]
    return {k: v["light"]["on"] for k, v in (await home.get_state())["rooms"].items()}


@pytest.mark.parametrize("said,room", [("turn on the hall light", "hallway"), ("bath light on", "bathroom"),
                                       ("turn on the bed light", "bedroom")])
async def test_a_short_room_name_finds_its_one_room(db, clock, said, room) -> None:  # type: ignore[no-untyped-def]
    home = BigHome(EventBus(), clock)
    inst, *_ = make(db, clock, home, mode="simulator")
    before = await lights(home)
    reply = await inst.answer(said, person=True)
    assert reply is not None and reply.startswith("Lights on:"), reply
    assert await lights(home) == {**before, room: True}


@pytest.mark.parametrize("said", ["turn on the kitchenette light", "turn on the backroom light",
                                  "turn on the guest bath light", "turn on the ba light", "turn on the hallways light"])
async def test_a_longer_or_partial_word_is_not_a_room(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    home = BigHome(EventBus(), clock)
    inst, *_ = make(db, clock, home, mode="simulator")
    before = await lights(home)
    reply = await inst.answer(said, person=True)
    assert await lights(home) == before
    assert reply is not None and "don't know a room" in reply, reply
