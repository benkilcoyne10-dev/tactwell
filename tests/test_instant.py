"""Instant commands: the everyday sentences answered in code, fast, with no model call."""
from __future__ import annotations

import time
from datetime import datetime, timedelta

import pytest

from basil.app import BasilApp
from basil.cos.instant import Instant, uptime_instant
from basil.events import EventBus
from basil.hal.offline import NoHome
from basil.hal.simulator import SimulatedHome
from basil.tools.reminders import ReminderService
from basil.undo import UndoJournal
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

    async def record_setting(self, key, old, label, source="voice"):  # type: ignore[no-untyped-def]
        self.records.append(("setting", label))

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
    both = "It's 10:00 AM, Thursday, November 26."
    assert await inst.answer("what's the time and date", person=True) == both
    assert await inst.answer("what is the date and the time?", person=False) == both


@pytest.mark.parametrize("said", ["He Dezil, what time is it?", "Hey Basel, what time is it", "Okay Bazil what's the time"])
async def test_misheard_name_still_answers_at_once(db, clock, said) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == "It's 10:00 AM."


async def test_he_without_the_name_is_not_a_greeting(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer("he what time is it", person=True) is None


@pytest.mark.parametrize("said,label,minutes", [
    ("set a timer for 10 minutes", "Timer", 10),
    ("Basil, 5 minute pasta timer", "Pasta timer", 5),
    ("timer for an hour and a half", "Timer", 90),
    ("set a timer for 20 minutes for the eggs", "Eggs timer", 20),
    ("start a timer for 1 hour 15 minutes", "Timer", 75),
    ("set a timer for twenty minutes", "Timer", 20),
    ("set a 20-minute timer", "Timer", 20),
    ("set a five minute timer", "Timer", 5),
    ("timer for forty-five minutes", "Timer", 45),
    ("set a timer for a couple of minutes", "Timer", 2),
    ("set a timer for 4 and a half minutes", "Timer", 4),
    ("set a 1 and a half hour timer", "Timer", 90),
    ("set a timer for one hour and thirty minutes", "Timer", 90),
])
async def test_timers_set(db, clock, said, label, minutes) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, undo = make(db, clock)
    reply = await inst.answer(said, person=True)
    assert reply is not None and reply.startswith(label + ":"), reply
    row = reminders.list()[0]
    assert row["kind"] == "timer" and round((row["due_at"] - clock.now().timestamp()) / 60) == minutes
    assert undo.records[0][0] == "reminder_cancel"


async def test_named_timer_left_and_cancel(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)
    await inst.answer("set a 10 minute pasta timer", person=True)
    await inst.answer("set a 20 minute eggs timer", person=True)
    left = await inst.answer("how long is left on the pasta timer", person=True) or ""
    assert "Pasta" in left and "Eggs" not in left
    assert "Eggs" in (await inst.answer("what timers do I have", person=True) or "")
    assert await inst.answer("cancel the laundry timer", person=True) is None  # no such timer: nothing cancelled
    assert len(reminders.list()) == 2
    assert (await inst.answer("cancel the pasta timer", person=True) or "").startswith("Cancelled Pasta timer")
    assert [r["text"] for r in reminders.list()] == ["Eggs timer"]


async def test_reminders_in_number_words(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst = make(db, clock)[0]
    for said in ("remind me in twenty minutes to stretch", "remind me to call mom in two hours"):
        assert (await inst.answer(said, person=True) or "").startswith("I'll remind you"), said


async def test_timer_pause_and_resume(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)
    await inst.answer("set a 10 minute pasta timer", person=True)
    clock.advance(timedelta(minutes=4))
    assert await inst.answer("pause the timer", person=True) == "Paused Pasta timer: 6 minutes left."
    clock.advance(timedelta(minutes=30))
    assert await reminders.check_due() == []
    assert await inst.answer("how long left on my timer", person=True) == "Pasta timer: paused, 6 minutes left."
    assert "8 minutes" in (await inst.answer("add 2 minutes to the timer", person=True) or "")
    assert await inst.answer("resume the pasta timer", person=True) == "Resumed Pasta timer: 8 minutes left."
    assert await inst.answer("resume the timer", person=True) == "That timer isn't paused."
    await inst.answer("pause the timer", person=True)
    assert await inst.answer("cancel the timer", person=True) == "Cancelled Pasta timer."
    assert await inst.answer("what timers do I have", person=True) == "No timers running."
    row = reminders.db.one("SELECT id FROM reminders")
    assert reminders.restore(row["id"]) == "paused"  # undoing the cancel doesn't start it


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


async def test_half_past_and_day_after_tomorrow(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)
    for said, ends in (("remind me at half past six to call mom", "at 6:30 PM: Call mom."),
                       ("remind me to call mom at a quarter to five", "at 4:45 PM: Call mom."),
                       ("remind me to call mom the day after tomorrow", "at 9:00 AM: Call mom."),
                       ("remind me the day after tomorrow at 3 pm to call mom", "at 3:00 PM: Call mom.")):
        reply = await inst.answer(said, person=True)
        assert reply is not None and reply.endswith(ends), (said, reply)
    assert len(reminders.list()) == 4


async def test_day_or_date_right_after_remind_me(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)
    for said, ends in (("remind me on friday to call mom", "at 9:00 AM: Call mom."),
                       ("remind me next tuesday at 5 pm to call mom", "at 5:00 PM: Call mom."),
                       ("remind me on the 15th to pay rent", "at 9:00 AM: Pay rent."),
                       ("remind me december 20th at 3 pm to wrap gifts", "at 3:00 PM: Wrap gifts."),
                       ("remind me friday evening about the game", "at 6:00 PM: The game.")):
        reply = await inst.answer(said, person=True)
        assert reply is not None and reply.endswith(ends), (said, reply)
    assert len(reminders.list()) == 5


async def test_a_date_past_this_week_is_said_as_a_date(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst = make(db, clock)[0]  # Thursday, November 26
    for said, reply in (("remind me december 25th to call mom", "I'll remind you on December 25 at 9:00 AM: Call mom."),
                        ("remind me on friday to call mom", "I'll remind you tomorrow at 9:00 AM: Call mom."),
                        ("remind me next tuesday to call mom", "I'll remind you Tuesday at 9:00 AM: Call mom.")):
        assert await inst.answer(said, person=True) == reply, said
    assert await inst.alarm("december 25th at 7 am") == "Alarm set for 7:00 AM on December 25. Say undo to take it back."


async def test_parts_of_a_day_and_weeks(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst = make(db, clock)[0]  # Thursday, November 26, 10 AM
    for said, reply in (("remind me tomorrow morning to run", "I'll remind you tomorrow at 9:00 AM: Run."),
                        ("remind me to run tomorrow night", "I'll remind you tomorrow at 8:00 PM: Run."),
                        ("remind me this afternoon to run", "I'll remind you at 1:00 PM: Run."),
                        ("remind me tomorrow evening at 7 to run", "I'll remind you tomorrow at 7:00 PM: Run."),
                        ("remind me in 2 weeks to run", "I'll remind you on December 10 at 10:00 AM: Run."),
                        ("remind me to run in a week", "I'll remind you on December 3 at 10:00 AM: Run.")):
        assert await inst.answer(said, person=True) == reply, said


@pytest.mark.parametrize("said,repeat,reply", [
    ("remind me every day at 9 pm to take vitamins", "daily", "I'll remind you every day at 9:00 PM: Take vitamins."),
    ("remind me to take vitamins daily at noon", "daily", "I'll remind you every day at 12:00 PM: Take vitamins."),
    ("remind me to stretch at 7 a.m. every weekday", "weekdays", "I'll remind you every weekday at 7:00 AM: Stretch."),
    ("remind me every monday at 8:30 am to pay", "weekly", "I'll remind you every Monday at 8:30 AM: Pay."),
])
async def test_repeating_reminders(db, clock, said, repeat, reply) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, undo = make(db, clock)
    assert await inst.answer(said, person=True) == reply
    assert [r["repeat"] for r in reminders.list()] == [repeat]
    assert undo.records[0][0] == "reminder_cancel"


async def test_reminder_list_says_which_ones_repeat(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst = make(db, clock)[0]
    await inst.answer("remind me every day at 9 pm to take vitamins", person=True)
    await inst.answer("remind me every monday at 8 am to pay", person=True)
    assert await inst.answer("what are my reminders", person=True) == \
        "Take vitamins, every day at 9:00 PM; Pay, every Monday at 8:00 AM."
    assert await inst.answer("any reminders today", person=True) == "Take vitamins, today at 9:00 PM."


async def test_repeating_reminder_without_am_or_pm_goes_to_the_model(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, _ = make(db, clock)
    assert await inst.answer("remind me every day at 9 to stretch", person=True) is None
    assert reminders.list() == []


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
    assert reply == f"Already off: {name}. (That's the simulator; Home Assistant isn't connected yet.)"
    assert (await home.get_state())["rooms"][room]["light"]["on"] is False
    assert (await inst.answer("lights on", person=True) or "").startswith("Which room:")  # no room: it asks (D24-6)
    everywhere = await inst.answer("turn on all the lights", person=True)
    assert everywhere is not None and everywhere.startswith("Lights on:")
    dim = await inst.answer(f"dim the {name} lights to 30%", person=True)
    assert dim is not None and "at 30%" in dim
    assert (await home.get_state())["rooms"][room]["light"]["brightness"] == 30
    dungeon = await inst.answer("turn on the dungeon lights", person=True) or ""
    assert dungeon.startswith("I don't know a room called dungeon. Which room: ") and dungeon.endswith("?"), dungeon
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
        out = await inst.answer(said, person=True)  # a question may be answered, never acted on
        assert out is None or out.startswith(("Yes,", "No,", "On:", "All the lights")), said
    assert await lights() == before
    # a polite request that ends in a question mark is still a command
    assert (await inst.answer("Basil, can you turn off all the lights?", person=True) or "").startswith("Already off:")
    assert (await inst.answer("Basil, can you turn off the lights?", person=True) or "").startswith("Which room:")


async def test_door_questions_read_the_sensors(db, clock) -> None:  # type: ignore[no-untyped-def]
    doors = {"front": {"name": "Front door", "open": False}, "garage_entry": {"name": "Garage entry door", "open": True}}

    class Home:
        async def get_state(self):  # type: ignore[no-untyped-def]
            return {"doors": doors}

    inst, *_ = make(db, clock, Home())
    assert await inst.answer("Is the front door open?", person=True) == "Front door is closed."
    assert await inst.answer("are the doors closed?", person=False) == "Garage entry door is open."
    doors["garage_entry"]["open"] = False
    assert await inst.answer("any doors open", person=True) == "The doors are closed."
    assert await inst.answer("is the garage door open", person=True) is None  # the big door has no sensor


async def test_add_time_to_a_timer(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    assert await inst.answer("add 5 minutes to the timer", person=True) == "No timers running."
    await inst.answer("set a pasta timer for 10 minutes", person=True)
    await inst.answer("set a 20 minute timer", person=True)
    assert await inst.answer("add five more minutes to the timer", person=True) == "Added 5 minutes. Timer: 25 minutes left."
    said = await inst.answer("Basil, put 2 minutes on the pasta timer", person=True)
    assert said == "Added 2 minutes. Pasta timer: 12 minutes left."
    # a name no timer has, or nobody speaking, goes to the model
    assert await inst.answer("add 5 minutes to the egg timer", person=True) is None
    assert await inst.answer("add 5 minutes to the timer", person=False) is None
    assert len(reminders.list()) == 2


async def test_what_reminders_do_i_have(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    assert await inst.answer("what reminders do I have?", person=True) == "No reminders set."
    await inst.answer("set a 20 minute timer", person=True)  # timers aren't reminders
    reminders.add("Call Mom", clock.now() + timedelta(hours=2))
    reminders.add("Pay the invoice", clock.now() + timedelta(days=1))
    assert await inst.answer("what are my reminders", person=True) == \
        "Call Mom, today at 12:00 PM; Pay the invoice, tomorrow at 10:00 AM."
    assert await inst.answer("any reminders tomorrow", person=True) == "Pay the invoice, tomorrow at 10:00 AM."
    for n in range(3):
        reminders.add(f"Later {n}", clock.now() + timedelta(days=10 + n))
    assert (await inst.answer("list my reminders", person=True)).endswith("December 6 at 10:00 AM; and 2 more.")
    assert await inst.answer("what are my reminders", person=False) is None


async def test_cancel_a_reminder_by_its_words(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, undo = make(db, clock)
    for text in ("Call Mom", "Dentist", "Pay the invoice", "Send the invoice", "Wait a moment"):
        reminders.add(text, clock.now() + timedelta(hours=2))
    assert await inst.answer("cancel my reminder to call mom", person=True) == "Cancelled your reminder: Call Mom."
    assert await inst.answer("Basil, delete the dentist reminder", person=True) == "Cancelled your reminder: Dentist."
    # two matches, no match, half a word, or nobody speaking: the model sorts it out
    for said in ("cancel the invoice reminder", "cancel the gym reminder", "cancel the mom reminder"):
        assert await inst.answer(said, person=True) is None, said
    assert await inst.answer("cancel my reminder to pay the invoice", person=False) is None
    assert [r["text"] for r in reminders.list()] == ["Pay the invoice", "Send the invoice", "Wait a moment"]
    assert [kind for kind, _ in undo.records] == ["reminder_restore", "reminder_restore"]


async def test_what_is_on_my_task_list(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.board import TaskBoard

    board = TaskBoard(db)
    inst = Instant(clock, db, None, board)
    assert await inst.answer("what's on my to-do list?", person=True) == "Nothing on your task list."
    await board.add("Call the bank.")
    assert await inst.answer("Basil, what are my tasks", person=True) == "1 task: Call the bank."
    for title in ("One", "Two", "Three"):
        await board.add(title)
    await board.add("Finished already", state="done")
    said = await inst.answer("read me my task list", person=True)
    assert said.startswith("4 tasks: ") and said.endswith("; and 1 more.") and "Finished" not in said
    assert await inst.answer("what are my tasks", person=False) is None


async def test_vague_words_name_nothing(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    reminders.add("Call the bank about my card", clock.now() + timedelta(hours=2))
    for said in ("cancel the reminder", "cancel my reminder", "cancel that reminder", "delete the next reminder"):
        assert await inst.answer(said, person=True) is None, said
    assert len(reminders.list()) == 1
    assert (await inst.answer("set another timer for 5 minutes", person=True)).startswith("Timer: 5 minutes")


async def test_mark_a_task_done_and_undo_it(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.board import TaskBoard
    from basil.undo import UndoJournal

    board = TaskBoard(db)
    undo = UndoJournal(db)
    undo.board = board
    inst = Instant(clock, db, None, board, None, undo)
    asks = await board.add("Call the dentist", state="waiting_on_you", question="Friday?", default_answer="yes")
    await board.add("Email Irma")
    await board.add("Email the landlord")
    assert await inst.answer("mark the dentist task as done", person=False) is None
    assert await inst.answer("Basil, check off email", person=True) is None  # two hold that word
    assert await inst.answer("mark it done", person=True) is None
    assert await inst.answer("mark the dentist task as done", person=True) == "Marked done: Call the dentist."
    assert board.get(asks["id"])["state"] == "done"
    assert (await undo.undo())["undone"] is True
    back = board.get(asks["id"])
    assert (back["state"], back["question"]) == ("waiting_on_you", "Friday?")
    assert await inst.answer("cross off email Irma from my list", person=True) == "Marked done: Email Irma."


async def test_next_reminder_is_only_the_soonest(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    assert await inst.answer("what's my next reminder", person=True) == "No reminders set."
    reminders.add("Water the plants", clock.now() + timedelta(days=1))
    reminders.add("Call the bank", clock.now() + timedelta(hours=2))
    assert await inst.answer("When is my next reminder?", person=True) == "Call the bank, today at 12:00 PM."


async def test_alarm_set_list_cancel(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, undo = make(db, clock)
    assert await inst.answer("when is my alarm", person=True) == "No alarms set."
    assert await inst.answer("Basil, set an alarm for 7 am", person=True) == \
        "Alarm set for 7:00 AM tomorrow. Say undo to take it back."
    assert await inst.answer("What alarms do I have?", person=True) == "Alarm: 7:00 AM tomorrow."
    assert await inst.answer("cancel my alarm", person=True) == "Alarm cancelled."
    assert reminders.list() == []
    assert [kind for kind, _ in undo.records] == ["reminder_cancel", "reminder_restore"]
    assert inst.stats()["hits"]["alarm"] == 1


async def test_alarm_leaves_the_unclear_to_the_model(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    for said in ("set an alarm for 7", "cancel my alarm", "disarm the alarm", "set the alarm system to away"):
        assert await inst.answer(said, person=True) is None, said
    await inst.answer("set an alarm for 7 am", person=True)
    await inst.answer("set an alarm for tomorrow at 8 am", person=True)
    assert await inst.answer("cancel my alarm", person=True) is None  # which one?
    assert await inst.answer("set an alarm for 9 am", person=False) is None
    assert len(reminders.list()) == 2


@pytest.mark.parametrize("said,day,hour,minute", [
    ("move my dentist reminder to 5 pm", 28, 17, 0),               # a time alone keeps the day
    ("Basil, push the dentist reminder to tomorrow", 27, 9, 30),   # "tomorrow" alone keeps the time
    ("reschedule the reminder about the dentist to tomorrow at 4:15 pm", 27, 16, 15),
    ("move the dentist reminder to 8 am tomorrow", 27, 8, 0),
    ("change my dentist reminder to Monday at noon", 30, 12, 0),
    ("move my dentist reminder to in 2 hours", 26, 12, 0),
])
async def test_move_reminder_and_undo(db, clock, said, day, hour, minute) -> None:  # type: ignore[no-untyped-def]
    reminders = ReminderService(db, EventBus(), clock)
    undo = UndoJournal(db, reminders=reminders, time_fn=lambda: clock.now().timestamp())
    inst = Instant(clock, db, reminders, Board(), None, undo, mode_fn=lambda: "live")
    was = (clock.now() + timedelta(days=2)).replace(hour=9, minute=30)
    row = reminders.add("Call the dentist", was)
    reply = await inst.answer(said, person=True) or ""
    assert reply.startswith("Moved.") and reply.endswith("Call the dentist."), reply
    due = datetime.fromtimestamp(reminders.get(row["id"])["due_at"], clock.now().tzinfo)
    assert (due.day, due.hour, due.minute) == (day, hour, minute)
    assert (await undo.undo())["undone"] is True
    assert reminders.get(row["id"])["due_at"] == was.timestamp()


async def test_move_reminder_leaves_the_unclear_to_the_model(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    reminders.add("Call the dentist", clock.now() + timedelta(hours=3))
    reminders.add("Call the bank", clock.now() + timedelta(hours=4))
    reminders.add("Take vitamins", clock.now() + timedelta(hours=5), repeat="daily")
    before = [r["due_at"] for r in reminders.list()]
    for said in ("move my dentist reminder to 5",           # morning or evening?
                 "move my call reminder to 5 pm",           # two of them
                 "move my gym reminder to 5 pm",            # none
                 "move that reminder to 5 pm",              # which?
                 "move my vitamins reminder to 5 pm",       # repeats: the whole series?
                 "move my dentist reminder to 7 am"):       # already past today
        assert await inst.answer(said, person=True) is None, said
    assert await inst.answer("move my dentist reminder to 5 pm", person=False) is None
    assert [r["due_at"] for r in reminders.list()] == before


async def test_move_the_alarm(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, _, undo = make(db, clock)
    assert await inst.answer("move my alarm to 8 am", person=True) is None  # none set
    await inst.answer("set an alarm for 7 am", person=True)
    assert await inst.answer("Basil, change my alarm to 8 am", person=True) == "Alarm moved to 8:00 AM tomorrow."
    assert await inst.answer("when is my alarm", person=True) == "Alarm: 8:00 AM tomorrow."
    assert undo.records[-1][0] == "reminder_move"
    await inst.answer("set an alarm for 9 am", person=True)
    assert await inst.answer("move my alarm to 10 am", person=True) is None  # which one?


async def test_reminders_for_a_day_include_repeats(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)  # Thursday 10 AM
    reminders.add("Take vitamins", clock.now() + timedelta(hours=1), repeat="daily")
    reminders.add("Stand up", clock.now() + timedelta(hours=2), repeat="weekdays")
    reminders.add("Call the bank", clock.now() + timedelta(days=1, hours=-1))
    assert await inst.answer("what reminders do I have tomorrow", person=True) == \
        "Call the bank, tomorrow at 9:00 AM; Take vitamins, tomorrow at 11:00 AM; Stand up, tomorrow at 12:00 PM."
    assert await inst.answer("what reminders do I have on Saturday", person=True) == \
        "Take vitamins, Saturday at 11:00 AM."
    reminders.db.execute("UPDATE reminders SET status='cancelled'")
    assert await inst.answer("any reminders on Friday", person=True) == "No reminders on Friday."
    assert await inst.answer("any reminders tomorrow", person=True) == "No reminders tomorrow."


async def test_undo_takes_back_added_time_and_a_new_task(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.board import TaskBoard

    reminders, board = ReminderService(db, EventBus(), clock), TaskBoard(db)
    undo = UndoJournal(db, reminders=reminders, time_fn=lambda: clock.now().timestamp())
    undo.board = board
    inst = Instant(clock, db, reminders, board, None, undo)
    await inst.answer("set a 20 minute timer", person=True)
    due = reminders.list()[0]["due_at"]
    await inst.answer("add 5 minutes to the timer", person=True)
    assert (await undo.undo())["undone"] and reminders.list()[0]["due_at"] == due

    await inst.answer("add buy salt to my tasks", person=True)
    assert (await undo.undo())["text"] == 'Done. I took "Buy salt" off your list.'
    assert board.list() == [] and board.list("parked")[0]["title"] == "Buy salt"
    assert len(reminders.list()) == 1  # the timer from before is left alone


async def test_whats_on_my_plate_merges_reminders_tasks_and_loops(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.board import OpenLoops, TaskBoard

    reminders, board = ReminderService(db, EventBus(), clock), TaskBoard(db)
    inst = Instant(clock, db, reminders, board)
    inst.loops = OpenLoops(db, EventBus())
    assert await inst.answer("what's on my plate this week", person=True) == "Nothing dated in the next week."
    today = clock.now().date()
    reminders.add("Call the bank", clock.now() + timedelta(days=1))
    reminders.add("Far off", clock.now() + timedelta(days=30))
    await board.add("Finish essay", due=(today + timedelta(days=2)).isoformat())
    await board.add("Someday thing")
    await inst.loops.add("Send Alex the form", due=(today - timedelta(days=1)).isoformat())
    said = await inst.answer("what is on my plate", person=True)
    assert said.index("Send Alex the form, was due") < said.index("Call the bank, tomorrow at") < said.index("Finish essay, due")
    assert "Far off" not in said and "Someday" not in said


async def test_what_did_i_get_done_today(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.board import OpenLoops, TaskBoard

    board = TaskBoard(db)
    inst = Instant(clock, db, None, board)
    inst.loops = OpenLoops(db, EventBus())
    assert await inst.answer("what did I get done today", person=True) == "Nothing checked off today."
    now = clock.now().timestamp()
    for title, when in (("Buy salt", now), ("Old job", now - 3 * 86400)):
        task = await board.add(title)
        await board.update(task["id"], state="done")
        db.execute("UPDATE tasks SET updated_at=? WHERE id=?", (when, task["id"]))
    loop = await inst.loops.add("Send the form")
    await inst.loops.close(loop["id"])
    db.execute("UPDATE open_loops SET closed_at=? WHERE id=?", (now, loop["id"]))
    assert await inst.answer("what have I done today", person=True) == "2 done today: Buy salt; Send the form."


async def test_what_can_i_undo(db, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.cos.board import TaskBoard

    reminders, board = ReminderService(db, EventBus(), clock), TaskBoard(db)
    at = [clock.now().timestamp()]
    undo = UndoJournal(db, reminders=reminders, time_fn=lambda: at[0])
    inst = Instant(clock, db, reminders, board, None, undo)
    assert await inst.answer("what can I undo", person=True) == "Nothing recent to undo."
    await inst.answer("add buy salt to my tasks", person=True)
    at[0] += 300
    await inst.answer("add call Mom to my tasks", person=True)
    said = await inst.answer("what can you undo", person=True)
    assert said.startswith("Newest first: new task: Call Mom, just now; new task: Buy salt, 5 minutes")


async def test_push_todays_reminders_to_tomorrow_and_undo(db, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(clock.now().replace(hour=9, minute=0))
    reminders = ReminderService(db, EventBus(), clock)
    undo = UndoJournal(db, reminders=reminders, time_fn=lambda: clock.now().timestamp())
    inst = Instant(clock, db, reminders, None, None, undo)
    a = reminders.add("One", clock.now() + timedelta(hours=1))
    b = reminders.add("Two", clock.now() + timedelta(hours=2))
    kept = [reminders.add("Daily", clock.now() + timedelta(hours=3), repeat="daily"),
            reminders.add("Wake", clock.now() + timedelta(hours=3), kind="alarm")]
    assert await inst.answer("move everything from today to tomorrow", person=True) == \
        "Moved 2 reminders to the same time tomorrow."
    assert reminders.get(a["id"])["due_at"] == a["due_at"] + 86400
    assert all(reminders.get(k["id"])["due_at"] == k["due_at"] for k in kept)
    assert (await undo.undo())["text"] == "Done. 2 of 2 back to today."
    assert [reminders.get(r["id"])["due_at"] for r in (a, b)] == [a["due_at"], b["due_at"]]
    assert await inst.answer("push today's reminders to tomorrow", person=True) == \
        "Moved 2 reminders to the same time tomorrow."


async def test_a_reminder_repeats_until_he_says_done(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock, SimulatedHome(EventBus(), clock), mode="simulator")
    start = clock.now()
    assert await inst.answer("done", person=True) is None  # nothing is ringing
    said = await inst.answer("remind me to take the trash out in 5 minutes until I say done", person=True)
    assert said.endswith("3 times at most.") and reminders.upcoming()[0]["text"] == "Take the trash out"
    assert await inst.answer("done", person=True) is None  # not rung yet

    async def ring(minutes: int) -> int:
        clock.freeze(start + timedelta(minutes=minutes))
        return len(await reminders.check_due())

    assert [await ring(m) for m in (5, 15, 25, 35, 45)] == [1, 1, 1, 1, 0]
    clock.freeze(start)
    await inst.answer("remind me to stretch in 5 minutes until I say done", person=True)
    assert await ring(5) == 1
    assert await inst.answer("I'm done", person=True) == "Okay, I'll stop reminding you: Stretch."
    assert await ring(15) == 0
    clock.freeze(start + timedelta(hours=3))
    start = clock.now()
    await inst.answer("remind me to stand in 5 minutes until I say done", person=True)
    assert await ring(5) == 1
    await inst.answer("snooze", person=True)  # the snoozed copy carries the repeat, the original stops
    assert [r["text"] for r in reminders.upcoming()] == ["Stand"]
    assert await ring(15) == 1 and await inst.answer("done", person=True) == "Okay, I'll stop reminding you: Stand."


class ThermoHome:
    def __init__(self, **state: object) -> None:
        self.state = state

    async def get_state(self) -> dict:
        return self.state


ROOMS = {"office": {"name": "Office", "temp_f": 71.4}, "gym": {"name": "Garage gym"}}


@pytest.mark.parametrize("said,reply", [
    ("what's the temperature in the office", "It's 71° in the office."),
    ("Basil, how warm is the office?", "It's 71° in the office."),
    ("how hot is it in the garage", "I can't read a temperature in the garage gym right now."),
    ("what's the temperature inside", "It's 68° inside."),
    ("how cold is it in the house right now", "It's 68° inside."),
    ("what's the temperature", None),
    ("what's the temperature outside", None),
    ("what's the temperature in the fridge", None),
])
async def test_room_temperature(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    home = ThermoHome(rooms=ROOMS, thermostat={"current_f": 68})
    inst, *_ = make(db, clock, home=home)
    assert await inst.answer(said, person=True) == reply


async def test_room_temperature_without_a_thermostat_or_house(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock, home=ThermoHome(rooms=ROOMS, thermostat={}))
    assert await inst.answer("what's the temperature inside", person=True) == "Office 71°."
    inst, *_ = make(db, clock, home=ThermoHome(connected=False, note="Home Assistant isn't answering."))
    assert await inst.answer("what's the temperature inside", person=True) == "Home Assistant isn't answering."


LIT = {"office": {"name": "Office", "light": {"on": True}}, "kitchen": {"name": "Kitchen", "light": {"on": False}},
       "porch": {"name": "Front step", "light": {"on": False, "unreachable": True}},
       "gym": {"name": "Garage gym", "no_light": True, "light": {"on": False}}}


@pytest.mark.parametrize("said,reply", [
    ("which lights are on", "On: office. I can't reach: front step."),
    ("did I leave any lights on?", "On: office. I can't reach: front step."),
    ("are any lights still on", "On: office. I can't reach: front step."),
    ("is the office light on", "Yes, the office light is on."),
    ("is the kitchen light off", "Yes, the kitchen light is off."),
    ("are the kitchen lights on", "No, the kitchen light is off."),
    ("is the front step light off", "I can't reach the front step light right now."),
    ("is the garage light on", None),
    ("is the fridge light on", None),
])
async def test_light_questions(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock, home=ThermoHome(rooms=LIT))
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said,reply", [
    ("when was there last motion in the kitchen", "The kitchen sensor has read clear since 3:12 PM."),
    ("when was the last movement in the office", "The office sensor has seen motion since 9:05 AM yesterday."),
    ("when did something last move in the porch", "I can't read the front step motion sensor right now."),
    ("when was there last motion in the attic", None),
    ("when did the front door last open", "The front door has read closed since 3:12 PM."),
    ("when was the front door last opened?", "The front door has read closed since 3:12 PM."),
    ("when did the back door last close", "I can't read the back door sensor right now."),
    ("when did the fridge door last open", None),
])
async def test_when_it_last_moved_or_opened(db, clock, said, reply) -> None:  # type: ignore[no-untyped-def]
    now = clock.now().replace(hour=16, minute=0, second=0, microsecond=0)
    clock.freeze(now)
    at = now.replace(hour=15, minute=12).isoformat()
    rooms = {"kitchen": {"name": "Kitchen", "motion": False, "last_motion": at},
             "office": {"name": "Office", "motion": True,
                        "last_motion": (now - timedelta(days=1)).replace(hour=9, minute=5).timestamp()},
             "porch": {"name": "Front step", "motion": False, "last_motion": at, "motion_unreadable": True}}
    doors = {"front": {"name": "Front door", "open": False, "changed_at": at},
             "back": {"name": "Back door", "open": None, "changed_at": at}}
    inst, *_ = make(db, clock, home=ThermoHome(rooms=rooms, doors=doors))
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said,locked,garage,thermo,reply", [
    ("is the front door locked?", True, None, {}, "The front door is locked."),
    ("is the front door unlocked", False, None, {}, "The front door is unlocked."),
    ("are the doors locked", None, None, {}, "I can't read the front door lock right now."),
    ("is the fridge door locked", True, None, {}, None),
    ("is the garage closed", True, False, {}, "The garage door is closed."),
    ("is the garage door still open", True, True, {}, "The garage door is open."),
    ("is the garage shut", True, None, {}, "I can't read the garage door right now."),
    ("what's the thermostat set to", True, None, {"current_f": 68, "target_f": 70, "mode": "heat"},
     "The thermostat is set to 70\u00b0."),
    ("what is the thermostat at", True, None, {"current_f": 68, "target_f": None, "mode": "off"}, "The thermostat is off."),
    ("what's the thermostat set to", True, None, {"current_f": None, "target_f": None, "mode": "off"},
     "I can't read the thermostat right now."),
    ("what's the thermostat set to", True, None, {"current_f": 68, "target_f": None, "mode": "heat_cool"}, None),
])
async def test_locks_garage_and_thermostat_read(db, clock, said, locked, garage, thermo, reply) -> None:  # type: ignore[no-untyped-def]
    class Home:  # no set_* methods: a read that tried to command anything would fail here
        async def get_state(self):  # type: ignore[no-untyped-def]
            return {"locks": {"front": {"name": "Front door", "locked": locked}},
                    "garage": {"open": garage}, "thermostat": thermo}

    inst, *_ = make(db, clock, home=Home())
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said,front,reply", [
    ("is anything open?", False, "Front door and Entry door are closed; that's all I have a door sensor on."),
    ("is everything closed", True, "Front door is open."),
    ("is anything still open", None,
     "Entry door is closed; that's all I have a door sensor on. I can't read the front door sensor right now."),
])
async def test_is_anything_open(db, clock, said, front, reply) -> None:  # type: ignore[no-untyped-def]
    doors = {"front": {"name": "Front door", "open": front}, "entry": {"name": "Entry door", "open": False}}
    inst, *_ = make(db, clock, home=ThermoHome(rooms={}, doors=doors))
    assert await inst.answer(said, person=True) == reply


async def test_uptime_and_set_a_stopwatch(db, clock) -> None:  # type: ignore[no-untyped-def]
    say = uptime_instant(lambda: time.time() - 3 * 3600 - 300)
    assert await say("how long have you been running", False) == ("I've been running for 3 hours 5 minutes.", "uptime")
    assert await say("how long have you been up?", True)
    assert await say("how long have you been a coach", True) is None
    inst, *_ = make(db, clock)
    assert await inst.answer("set a stopwatch", person=True) == "Stopwatch started."

async def test_rest_and_named_timer_wordings(db, clock) -> None:  # type: ignore[no-untyped-def]
    inst, reminders, *_ = make(db, clock)
    for said in ("rest for 90 seconds", "start a 2 minute rest", "timer for the chicken for 25 minutes"):
        assert await inst.answer(said, person=True), said
    assert "Chicken" in str(await inst.answer("how long on the chicken", person=True))
    assert await inst.answer("how long on the roast", person=True) is None  # no such timer: the model's
    assert await inst.answer("rest for a while", person=True) is None
