"""D27-6 step 2: a changed mind between two real names teaches nothing."""
import json

import pytest

from basil.db import Database
from basil.memory import corrections as corr
from basil.memory.store import MemoryStore
from basil.undo import SCHEMA as UNDO_SCHEMA

NAMES = ["desk lamp", "floor lamp", "porch light", "patio light", "garage light", "bedroom light", "office light",
         "bedroom", "office"]


class Clock:
    t = 1_772_445_600.0  # Mar 2 2026, mid-morning

    def __call__(self) -> float:
        return self.t


def fresh():  # type: ignore[no-untyped-def]
    db = Database(":memory:")
    db.conn.executescript(UNDO_SCHEMA)
    clock = Clock()

    async def names(where: str) -> list[str]:
        return NAMES if where == "house" else []

    return corr.Corrections(MemoryStore(db, time_fn=clock), names=names), clock


def lit(name: str) -> dict:  # type: ignore[type-arg]
    return {"name": "set_light", "input": {"name": name, "on": True}, "ok": True, "result": json.dumps({"ok": True})}


async def teach(c, clock, first: str, wrong: str, said: str, right: str):  # type: ignore[no-untyped-def]
    turn = await c.before(first, "chat", "console")
    await c.after(turn, f"{wrong} on.", [lit(wrong)], session="console")
    clock.t += 15
    fix = await c.before(said, "chat", "console")
    await c.after(fix, "Done.", [lit(right)], session="console")
    clock.t += 10
    if "console" in c._offers:
        yes = await c.before("Yes.", "chat", "console")
        await c.after(yes, "Okay.", [], session="console")
    clock.t += 86400
    c._last.clear()
    return fix


@pytest.mark.parametrize("first,wrong,said,right", [
    ("turn on the porch light", "porch light", "no, the patio light instead", "patio light"),
    ("turn on the garage light", "garage light", "no, the bedroom light", "bedroom light"),
])
async def test_a_changed_mind_between_two_real_names_teaches_nothing(first, wrong, said, right) -> None:  # type: ignore[no-untyped-def]
    c, clock = fresh()
    fix = await teach(c, clock, first, wrong, said, right)
    assert not c.lessons(kinds="all") and "from now on" not in fix.note.lower(), fix.note
    assert (await c.apply(first))[0] == first
