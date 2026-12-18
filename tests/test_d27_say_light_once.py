"""D27-6 step 1: a lesson about one word goes into later requests without saying "light" twice."""
import json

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


async def test_the_meant_name_goes_in_without_saying_light_twice() -> None:
    c, clock = fresh()
    await teach(c, clock, "turn on the outside light", "garage light", "no, the porch light", "porch light")
    assert c.lessons(kinds="all")
    assert (await c.apply("turn on the outside light"))[0] == "turn on the porch light"
    assert (await c.apply("switch the outside light off"))[0] == "switch the porch light off"
    assert (await c.apply("turn on the outside lights"))[0] == "turn on the porch lights"


async def test_the_light_in_a_room_names_the_room_once() -> None:
    c, clock = fresh()
    await teach(c, clock, "turn on the light in the back room", "office light", "no, I meant the bedroom light",
                "bedroom light")
    got, used = await c.apply("switch on the light in the back room")
    assert used and got == "switch on the light in the bedroom", got


def test_only_house_words_are_said_once() -> None:
    assert corr.say_once("turn on the porch light light") == "turn on the porch light"
    assert corr.say_once("porch light lights on") == "porch lights on"
    assert corr.say_once("I had had enough") == "I had had enough"
