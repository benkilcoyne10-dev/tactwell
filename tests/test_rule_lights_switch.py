"""More ways to switch a light by rule: "put ... on" and "shut off", and never a room called
"put the bedroom"."""
from __future__ import annotations

import pytest

from basil.events import EventBus
from basil.hal.simulator import SimulatedHome
from tests.test_instant import make


@pytest.mark.parametrize("said,room,on", [
    ("put the bedroom lights on", "bedroom", True),
    ("shut off the kitchen lights", "kitchen", False),
    ("shut the kitchen lights off", "kitchen", False),
])
async def test_more_switch_wordings(db, clock, said, room, on) -> None:  # type: ignore[no-untyped-def]
    home = SimulatedHome(EventBus(), clock)
    home.rooms["kitchen"]["light"]["on"] = True
    inst, *_ = make(db, clock, home, mode="simulator")
    reply = await inst.answer(said, person=True)
    assert reply is not None and reply.startswith("Lights"), reply
    assert home.rooms[room]["light"]["on"] is on


@pytest.mark.parametrize("said", ["leave the porch light on", "keep the kitchen lights on",
                                  "she told me to turn off the light", "kill the alarm"])
async def test_not_a_room_and_not_a_switch(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    home = SimulatedHome(EventBus(), clock)
    inst, *_ = make(db, clock, home, mode="simulator")
    assert await inst.answer(said, person=True) is None
