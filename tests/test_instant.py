"""Instant commands: the everyday sentences answered in code, fast, with no model call."""
from __future__ import annotations

import time
from datetime import timedelta

import pytest

from basil.app import BasilApp
from basil.cos.instant import Instant
from basil.events import EventBus
from basil.hal.offline import NoHome
from basil.hal.simulator import SimulatedHome
from basil.tools.reminders import ReminderService
from tests.conftest import FakeAnthropic


class Board:
    def __init__(self) -> None:
        self.added: list[str] = []

    async def add(self, title: str, **kw: object) -> dict:
        self.added.append(title)
        return {"id": len(self.added), "title": title}


class Undo:
    def __init__(self) -> None:
        self.records: list[tuple] = []

    async def record(self, kind, label, inverse=None, source=""):  # type: ignore[no-untyped-def]
        self.records.append((kind, label))

    async def snapshot(self):  # type: ignore[no-untyped-def]
        return {}

    async def record_house(self, label, before, source=""):  # type: ignore[no-untyped-def]
        self.records.append(("house", label))


def make(db, clock, home=None, mode="live"):  # type: ignore[no-untyped-def]
    reminders = ReminderService(db, EventBus(), clock)
    board, undo = Board(), Undo()
    return Instant(clock, db, reminders, board, home, undo, mode_fn=lambda: mode), reminders, board, undo


async def test_time_and_date(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer("Basil, what time is it?", person=True) == "It's 10:00 AM."
    assert await inst.answer("what's the date today", person=True) == "Thursday, November 26."
    assert await inst.answer("What day is it", person=False) == "Thursday, November 26."  # reading is fine


@pytest.mark.parametrize("said,label,minutes", [
    ("set a timer for 10 minutes", "Timer", 10),
    ("Basil, 5 minute pasta timer", "Pasta timer", 5),
    ("timer for an hour and a half", "Timer", 90),
    ("set a timer for 20 minutes for the eggs", "Eggs timer", 20),
    ("start a timer for 1 hour 15 minutes", "Timer", 75),
])
async def test_timers_set(db, clock, said, label, minutes) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, undo = make(db, clock)
    reply = await inst.answer(said, person=True)
    assert reply is not None and reply.startswith(label + ":"), reply
    row = reminders.list()[0]
    assert row["kind"] == "timer" and round((row["due_at"] - clock.now().timestamp()) / 60) == minutes
    assert undo.records[0][0] == "reminder_cancel"


async def test_timer_left_and_cancel(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)
    assert await inst.answer("how much time is left", person=True) == "No timers running."
    await inst.answer("set a timer for 10 minutes", person=True)
    clock.advance(timedelta(minutes=3, seconds=30))
    assert await inst.answer("how long left on my timer", person=True) == "Timer: 6 minutes 30 seconds left."
    await inst.answer("2 minute tea timer", person=True)
    assert await inst.answer("cancel the timer", person=True) == "Cancelled Tea timer. 1 still running."
    assert await inst.answer("cancel all timers", person=True) == "Cancelled Timer."
    assert reminders.list() == []


async def test_reminders_both_word_orders(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)
    assert await inst.answer("remind me in 20 minutes to call the clerk", person=True) == \
        "I'll remind you at 10:20 AM: Call the clerk."
    assert await inst.answer("remind me to move the truck at 6 pm", person=True) == \
        "I'll remind you at 6:00 PM: Move the truck."
    assert await inst.answer("remind me tomorrow at 9 to email Dana", person=True) == \
        "I'll remind you tomorrow at 9:00 AM: Email Dana."
    assert len(reminders.list()) == 3
    bad = await inst.answer("remind me at noonish to stretch", person=True)
    assert bad is not None and "couldn't pin down" in bad and len(reminders.list()) == 3


async def test_in_or_at_inside_the_task_is_not_the_time(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)
    for said in ("remind me to turn in my essay", "remind me to look at the budget",
                 "remind me to turn in 2 essays on Friday"):
        assert await inst.answer(said, person=True) is None, said
    assert reminders.list() == []
    assert await inst.answer("remind me to check in with Dana at 5 pm", person=True) == \
        "I'll remind you at 5:00 PM: Check in with Dana."
    assert await inst.answer("remind me in an hour and a half to call mom", person=True) == \
        "I'll remind you at 11:30 AM: Call mom."
    assert await inst.answer("remind me to stretch in 2 hours and a half", person=True) == \
        "I'll remind you at 12:30 PM: Stretch."


async def test_task_words_alone_add_nothing(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, _, board, _ = make(db, clock)
    for said in ("task manager is frozen again", "to-do list for today?", "task board"):
        assert await inst.answer(said, person=True) is None, said
    for said in ("add a task call the clerk", "task: salt the steps", "make a to-do, buy bulbs"):
        assert await inst.answer(said, person=True), said
    assert board.added == ["Call the clerk", "Salt the steps", "Buy bulbs"]


async def test_add_task(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, _, board, _ = make(db, clock)
    assert await inst.answer("add buy salt for the driveway to my tasks", person=True) == \
        "Added to your tasks: Buy salt for the driveway."
    assert await inst.answer("new task: print application papers", person=True) == \
        "Added to your tasks: Print application papers."
    assert board.added == ["Buy salt for the driveway", "Print application papers"]


async def test_writes_are_for_people_only(db, clock) -> None:  # type: ignore[no-untyped-def]
    home = SimulatedHome(EventBus(), clock)
    inst, reminders, board, _ = make(db, clock, home, mode="simulator")
    for said in ("set a timer for 10 minutes", "remind me in 5 minutes to stretch", "add milk to my list",
                 "turn off the lights", "set the thermostat to 70", "cancel the timer"):
        assert await inst.answer(said, person=False) is None, said
    assert reminders.list() == [] and board.added == []


async def test_lights_and_thermostat_simulator_says_so(db, clock) -> None:  # type: ignore[no-untyped-def]
    home = SimulatedHome(EventBus(), clock)
    inst, _, _, undo = make(db, clock, home, mode="simulator")
    logged: list[tuple[str, str]] = []
    inst.memory = type("Log", (), {"log_action": lambda self, d, a, source="": logged.append((d, a))})()
    room = next(iter((await home.get_state())["rooms"]))
    name = room.replace("_", " ")
    reply = await inst.answer(f"turn off the {name} lights", person=True)
    assert reply == f"Lights off: {name}. (That's the simulator; Home Assistant isn't connected yet.)"
    assert (await home.get_state())["rooms"][room]["light"]["on"] is False
    everywhere = await inst.answer("lights on", person=True)
    assert everywhere is not None and everywhere.startswith("Lights on:")
    dim = await inst.answer(f"dim the {name} lights to 30%", person=True)
    assert dim is not None and "at 30%" in dim
    assert (await home.get_state())["rooms"][room]["light"]["brightness"] == 30
    assert await inst.answer("turn on the dungeon lights", person=True) == "I don't know a room called dungeon."
    assert (await inst.answer("set the thermostat to 68", person=True) or "").startswith("Thermostat set to 68.")
    assert (await home.get_state())["thermostat"]["target_f"] == 68
    assert "outside" in (await inst.answer("set the heat to 95", person=True) or "")
    assert ("house", "lights off") in undo.records
    assert logged[0] == (f"light.{room}", "off") and logged[-1] == ("thermostat", "68F")


async def test_no_house_yet_is_plain_about_it(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock, NoHome(EventBus()), mode="off")
    assert "isn't connected yet" in (await inst.answer("turn off the lights", person=True) or "")
    assert "isn't connected yet" in (await inst.answer("set the thermostat to 68", person=True) or "")


async def test_real_questions_still_reach_the_brain(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock, SimulatedHome(EventBus(), clock), mode="simulator")
    for said in ("what time does the clerk's office open on Monday", "how do kitchen timers work",
                 "should I get smart lights for the garage", "remind me what Dana said about the grant",
                 "what's the date of the primary", "unlock the front door", "open the garage", "add it up for me"):
        assert await inst.answer(said, person=True) is None, said


async def test_fast_and_counted(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    t0 = time.perf_counter()
    for _ in range(20):
        await inst.answer("what time is it", person=True)
    assert (time.perf_counter() - t0) / 20 < 0.3  # well under 300 ms each, no model call
    await inst.answer("set a timer for 1 minute", person=True)
    s = inst.stats()
    assert s["hits"] == {"time": 20, "timer": 1} and s["total"] == 21 and s["last_ms"] < 300


async def test_wired_into_chat_with_no_model_call_and_switch(settings, clock) -> None:  # type: ignore[no-untyped-def]
    client = FakeAnthropic()
    basil = BasilApp(settings, client, clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        out = await basil.chat("set a timer for 10 minutes", session="zz-test-instant", source="hud")
        assert out.get("protocol") and out["text"].startswith("Timer: 10 minutes")
        assert client.stream_calls == []
        auto = await basil.chat("set a timer for 10 minutes", session="zz-test-instant", source="autonomous")
        assert not str(auto.get("text", "")).startswith("Timer:")  # a background turn never takes the fast path
        basil.flags.set("23-instant-commands", False)
        assert basil.instant.stats()["hits"].get("time") is None
        off = await basil.run_protocol_text("what time is it")
        assert off is None or not off.startswith("It's ")
    finally:
        await basil.stop()


async def test_light_questions_and_delays_switch_nothing(db, clock) -> None:  # type: ignore[no-untyped-def]
    home = SimulatedHome(EventBus(), clock)
    inst, *_ = make(db, clock, home, mode="simulator")

    async def lights() -> dict:
        return {k: dict(r["light"]) for k, r in (await home.get_state())["rooms"].items()}

    before = await lights()
    for said in ("kitchen lights on?", "lights off?", "are the lights on?", "are the lights on",
                 "is the kitchen light off", "any lights on", "did I leave the lights on",
                 "turn off the lights in ten minutes", "turn off the kitchen lights in an hour",
                 "lights off in 5 minutes"):
        assert await inst.answer(said, person=True) is None, said
    assert await lights() == before
    # a polite request that ends in a question mark is still a command
    assert (await inst.answer("Basil, can you turn off the lights?", person=True) or "").startswith("Lights off:")
