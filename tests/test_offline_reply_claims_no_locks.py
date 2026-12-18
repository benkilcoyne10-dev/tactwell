"""The offline lines say only what still works: "lock the front door" is never done in code, so they don't claim locks."""
from __future__ import annotations

from basil.brain import local_engine
from basil.events import EventBus
from basil.hal.simulator import SimulatedHome
from basil.netwatch import NO_MIND_REPLY, OFFLINE_REPLY
from tests.test_instant import make


def test_the_offline_lines_do_not_claim_locks() -> None:
    for line in (OFFLINE_REPLY, NO_MIND_REPLY, local_engine.OFFLINE_RULES):
        assert "lock" not in line.lower(), line
        assert "Lights, timers and reminders still work." in line, line


async def test_lock_the_front_door_is_not_done_in_code(db, clock) -> None:  # type: ignore[no-untyped-def]
    home = SimulatedHome(EventBus(), clock)
    inst, *_ = make(db, clock, home, mode="simulator")
    before = (await home.get_state())["locks"]
    reply = await inst.answer("lock the front door", person=True)
    assert (await home.get_state())["locks"] == before
    assert reply is None or "locked" not in reply.lower(), reply
