"""Filler words before an ask ("um", "so", "just set…") and a few plain rewordings, answered without the model."""
import pytest

from tests.test_instant import make


@pytest.mark.parametrize("said,reply", [
    ("um what time is it", "It's 10:00 AM."),
    ("can you tell me what time it is", "It's 10:00 AM."),
    ("and Basil what day is it", "Thursday, November 26."),
    ("remind me what day it is", "Thursday, November 26."),
    ("quick question what's 9 times 9", "That's 81."),
    ("can you set a timer for 5 minutes for me", "Timer: 5 minutes, done at 10:05 AM."),
    ("i need a timer for 20 minutes", "Timer: 20 minutes, done at 10:20 AM."),
    ("just set an alarm at 330 pm", "Alarm set for 3:30 PM. Say undo to take it back."),
])
async def test_filler(db, clock, said, reply):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)  # 10:00 AM
    assert await inst.answer(said, person=True) == reply


async def test_shut_off_the_timer(db, clock):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    await inst.answer("set a timer for 5 minutes", person=True)
    assert (await inst.answer("shut off the timer", person=True)).startswith("Cancelled")


@pytest.mark.parametrize("said", ["no I meant seven times five", "No, I meant 7 times 5", "what about 7 times 5"])
async def test_corrected_sum(db, clock, said):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == "That's 35."


async def test_what_about_anything_else_is_not_a_sum(db, clock):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer("what about my dentist", person=True) is None


@pytest.mark.parametrize("said,reply", [("what's seven plus five", "That's 12."),
                                        ("what is twenty one divided by three", "That's 7.")])
async def test_number_word_sums(db, clock, said, reply):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer(said, person=True) == reply


@pytest.mark.parametrize("said,same_as", [
    ("in an hour remind me to call mom", "remind me to call mom in an hour"),
    ("don't let me forget to take out the trash at 8 pm", "remind me to take out the trash at 8 pm"),
    ("spell necessary for me", "how do you spell necessary"),
])
async def test_said_another_way(db, clock, said, same_as):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    reply = await inst.answer(said, person=True)
    assert reply and reply == await inst.answer(same_as, person=True)


async def test_forget_without_a_time_stays_the_models(db, clock):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)
    assert await inst.answer("don't let me forget to buy milk", person=True) is None


async def test_next_alarm_and_next_timer(db, clock):  # type: ignore[no-untyped-def]
    inst, *_ = make(db, clock)  # 10:00 AM
    await inst.answer("set an alarm for 3 pm", person=True)
    await inst.answer("set a timer for 5 minutes", person=True)
    assert await inst.answer("what's my next alarm", person=True) == "Your alarm goes off in 5 hours, at 3:00 PM."
    for said in ("when is my next timer going off", "when does my next timer go off"):
        assert await inst.answer(said, person=True) == "Timer: 5 minutes left, done at 10:05 AM.", said
