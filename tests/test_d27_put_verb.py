"""D27-3: a request that names one clear device and room acts; it doesn't ask or refuse."""
import pytest

from basil.events import EventBus
from basil.hal.simulator import SimulatedHome
from tests.test_instant import make


async def test_put_works_like_turn(db, clock) -> None:  # type: ignore[no-untyped-def]
    home = SimulatedHome(EventBus(), clock)
    inst, *_ = make(db, clock, home, mode="simulator")
    reply = await inst.answer("put the kitchen light on", person=True)
    assert reply is not None and reply.startswith("Lights on: kitchen"), reply
