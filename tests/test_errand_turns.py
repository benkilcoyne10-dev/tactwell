"""An errand gets its result and nothing else; the friend lines wait for a turn where the user is talking.

Replays Dec 9 to 14, scrubbed: a music command came back with "Good to see you, by the way.", and a quick check got
the day's question, which then wasn't there for the evening chat. Also: the history now keeps when his first words
showed, not only when the whole reply ended (plan turns ran 20 to 83 s with nothing to say how long he waited)."""
from __future__ import annotations

import json

import pytest

from basil.cos.bond import Bond
from basil.cos.closeness import PRIVATE, Closeness, channel_line, errand
from basil.memory.store import MemoryStore
from tests.conftest import FakeAnthropic, text_message
from tests.test_brain import brain
from tests.test_closeness import Learning, Mood

# The user's own turns from the week, reworded where they named a person, a place or a device
ERRANDS = ["put music on the speaker", "yes", "yes to the room plan", "330 pm", "just set an alarm at 330 pm",
           "Switch the sound output to the desk speaker and keep the music playing through it.",
           "Quick check, text only: what do I have going on today, and is there anything left for the errand?",
           "Anything left on the fresh start plan?", "Turn on reading mode in the living room.",
           "Yeah, maybe one screen.", "Yes, save all of it as written.",
           "save it (the room-presence plan from idea 1, to projects/room-presence/plan.md)",
           "On task 5, the GitHub scout list: try idea 2. Write the plan to a note under projects/ and put where it "
           "is on this task. Install nothing and change nothing else.",
           "From Claude chat, at the user's request. Add a mission to my life plan called \"New path\", save it as "
           "projects/new-path/plan.md, and put the dated steps on the Next 90 days horizon, one per line. " * 2]
TALK = ["going to game now", "I need to know.", "how are you doing today?", "what do you think about the move?",
        "I had a rough day", "we closed on the house today", "that pizza place by the house"]


@pytest.fixture
def close(db, clock):  # type: ignore[no-untyped-def]
    return Closeness(db, clock, Bond(db, clock), Mood("proud", "you knocked out 3 plan steps today"), Learning())


@pytest.mark.parametrize("said", ERRANDS)
def test_the_weeks_errands_read_as_errands(said: str) -> None:
    assert errand(said)


@pytest.mark.parametrize("said", TALK)
def test_talking_still_reads_as_talking(said: str) -> None:
    assert not errand(said)


async def test_an_errand_gets_the_channel_and_spends_nothing(close: Closeness) -> None:
    close.bond.add_moment("Ate pizza on the floor of the new house", "2026-11-20")
    assert await close.context("put music on the speaker", "hud") == [channel_line(PRIVATE)]  # before: + a check-in
    assert await close.context("Quick check: anything left on the house plan?", "hud") == [channel_line(PRIVATE)]
    assert close.db.get_setting("closeness.checkin_day", "") == ""  # the day's one check-in is still there
    lines = await close.context("going to game now", "hud")  # then he's talking: it's offered here
    assert len(lines) == 2 and "you knocked out 3 plan steps today" in lines[1]


async def test_the_days_question_waits_for_a_chat(close: Closeness) -> None:
    from basil.brain.persona import set_closeness

    set_closeness(close.db, "close")  # the day's question is asked only at Close (0.1.6's closeness setting)
    close.mood = Mood("", "")  # a quiet day: the question is what's left to offer
    assert await close.context("what's on today?", "hud") == [channel_line(PRIVATE)]
    lines = await close.context("long week", "hud")
    assert len(lines) == 2 and "A question you'd like to ask them today" in lines[1]


async def test_the_history_keeps_when_the_first_words_showed(settings, bus, db) -> None:  # type: ignore[no-untyped-def]
    reply = await brain(settings, bus, FakeAnthropic([text_message("Playing on the speaker.")]),
                        memory=MemoryStore(db)).ask("put music on the speaker", session="console", source="hud")
    assert reply.text == "Playing on the speaker."
    meta = json.loads(db.one("SELECT meta FROM episodes WHERE role='assistant' ORDER BY id DESC")["meta"])
    assert isinstance(meta["first_ms"], int) and 0 <= meta["first_ms"] <= meta["ms"]  # before: only "ms"
    assert not bus._subs or all(h.__name__ != "first_words" for _, h in bus._subs)  # nothing left listening
