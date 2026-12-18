"""Moments that never welcome a joke, by class, and the check an aside must pass before it is said (Dec 17)."""
from __future__ import annotations

import pytest

from basil.brain import wit
from basil.brain.wit import Fact, check_remark, choose

TIMER = [Fact("timer", "the 3rd timer set today")]


@pytest.mark.parametrize(("said", "told"), [
    ("When is the memorial service on Saturday?", "Memorial service for Aunt Ruth, Saturday 11:00 AM."),
    ("What's on Friday?", "Wake for Tom, Friday 6:00 PM."),
    ("Remind me to send the card tomorrow.", "Reminder set: send the condolence card, tomorrow 9:00 AM."),
    ("My grandfather passed away last night.", ""),
    ("What's on Saturday?", "Burial at Oak Hill, 10:00 AM."),
    ("How did my race go?", "Race result: 1:52:10. Goal: 1:45:00."),
    ("What was my time in the 10K?", "10K: 52:40. Target: 50:00."),
    ("Did I hit my step goal?", "Steps today: 6,210 of 10,000."),
    ("How did the swim meet go?", "4th place, 2.1 s over the qualifying time."),
    ("I booked the dentist twice, which one do I cancel?", "Dentist Tue 10:00 AM, Dentist Wed 10:00 AM."),
    ("Oops, I set two alarms by accident.", "Alarms: 6:30 AM, 6:30 AM."),
    ("Did I double book Friday?", "Friday: team lunch 12:00 PM and client call 12:00 PM."),
    ("Cancel the duplicate meeting I made.", "Two 'Budget review' events at 3:00 PM."),
])
def test_a_loss_a_goal_or_their_own_slip_gets_no_joke(said: str, told: str) -> None:
    for level in ("light", "full"):
        assert not choose(said, told, TIMER, level).allowed


def test_a_fact_about_a_loss_is_never_offered() -> None:
    funeral = [Fact("tasks", "\"order flowers for the funeral\" has been on the list for 3 days")]
    assert not choose("Morning!", "", funeral, "full").allowed
    assert choose("Morning!", "", TIMER, "full").allowed  # the same moment with an everyday fact


@pytest.mark.parametrize(("line", "kept"), [
    ("At this rate the kitchen runs on timers.", True),
    ("NONE", False),
    ("The 3rd timer set today.", False),                  # the fact read out
    ("Three timers, and counting!", False),                # an exclamation
    ("Another timer? The kitchen must be busy", False),   # a question
    ("The 7th timer is surely coming.", False),            # a number that isn't in the fact
    ("Cooking, apparently, is a full-time job.", False),   # off its fact
    ("Timers again, like the diet you forgot.", False),    # body, a slip
])
def test_an_aside_is_checked_before_it_is_said(line: str, kept: bool) -> None:
    assert bool(check_remark(line, TIMER[0], "Morning!", "Morning. Two meetings today.")) is kept


def test_the_aside_prompt_sees_only_the_fact() -> None:
    assert wit.remark_prompt(TIMER[0]) == "Fact: the 3rd timer set today\nAside:"


async def test_the_aside_is_added_after_the_whole_answer(settings, bus) -> None:  # type: ignore[no-untyped-def]
    from typing import Any

    from basil.brain.engine import Brain
    from basil.skills.registry import ToolRegistry
    from tests.conftest import FakeAnthropic, text_message

    b = Brain(settings, ToolRegistry(), bus, client=FakeAnthropic(script=[text_message("Morning. Two meetings today.")]))
    heard: list[str] = []

    async def after(said: str, source: str, room: Any, reply: Any) -> str:
        heard.append(reply.text)  # it sees the answer as written, with nothing of its own in it
        return "At this rate the kitchen runs on timers."

    async def keep(event: Any) -> None:
        heard.append(event.data.get("delta", ""))

    b.after_fn = after
    bus.subscribe("brain.text", keep)
    reply = await b.ask("Morning!", session="s", source="chat")
    assert reply.text == "Morning. Two meetings today. At this rate the kitchen runs on timers."
    assert heard[-1] == " At this rate the kitchen runs on timers."  # the last words out, after the answer
    assert "Morning. Two meetings today." in heard[:-1]


def test_a_turn_of_phrase_is_never_said_twice() -> None:
    first = check_remark("The pasta has become a weekly companion.", Fact("timer", "the fourth pasta timer this week"))
    assert first
    bins = Fact("tasks", "the bins reminder has been set every week for two months")
    assert not check_remark("The bins have become a weekly companion.", bins, before=[first])
    assert check_remark("The bins keep a stricter calendar than most.", bins, before=[first])


@pytest.mark.parametrize(("reply", "said", "known", "ok"), [
    ("It's 2:30 tomorrow. The dentist runs on time.", "when's my dentist appointment", "", True),
    ("Yes, the back door is locked.", "is the back door locked", "", True),
    ("Done. The hallway light is off.", "turn off the hallway light", "", True),
    ("Tuesday is trash day.", "when's trash day", "notes: trash pickup Tuesday", True),
    ("[amused] Lights off: kitchen.", "kitchen lights off", "", True),
    ("The kitchen seems to be running on a schedule today.", "how long is left on the oven timer",
     "timers: oven 12 min left", False),  # the remark where the answer should be
    ("The Focus playlist has played every afternoon this week.", "how far was my run",
     "workouts today: run 5.2 km", False),
    ("", "what time is it", "", False),
])
def test_an_aside_only_follows_a_plain_answer(reply: str, said: str, known: str, ok: bool) -> None:
    fact = "the Focus playlist has played every afternoon this week" if "Focus" in reply else "the 4th timer set today"
    assert wit.answered(reply, said, known, fact) is ok


def test_every_local_prompt_puts_the_answer_first() -> None:
    from basil.brain import local_engine as le
    from basil.brain.persona import build_system_prompt

    for budget in (le.COMPACT_SYSTEM_BUDGET, le.SYSTEM_BUDGET):  # the compact cut drops the persona's own line
        assert le.ANSWER_FIRST in le.local_system(build_system_prompt("Sam"), budget)


async def test_no_aside_when_the_reply_opens_with_a_remark(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from types import SimpleNamespace

    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    class Local:
        asked = 0

        async def complete(self, *_: object, **__: object) -> str:
            self.asked += 1
            return "At this rate the kitchen runs on timers."

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        basil.brain.local = local = Local()
        t = clock.now().timestamp()
        for i in range(3):
            basil.db.execute("INSERT INTO reminders(kind, text, due_at, created_at) VALUES('timer', 'tea', ?, ?)",
                             (t, t - i))
        quip = SimpleNamespace(text="Another timer joins the set today.", tool_calls=[])
        assert await basil._wit_after("Morning!", "chat", None, quip) == ""  # the answer is missing: no aside
        assert local.asked == 0
        basil.db.set_setting(wit.LAST, "{}")  # the same moment again, with the answer said first
        plain = SimpleNamespace(text="Morning. Two meetings today.", tool_calls=[])
        assert await basil._wit_after("Morning!", "chat", None, plain) == "At this rate the kitchen runs on timers."
    finally:
        await basil.stop()
