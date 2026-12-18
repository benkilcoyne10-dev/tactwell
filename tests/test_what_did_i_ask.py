"""'What did I just ask?' reads back this room's last question, for two minutes, with no model call."""
from __future__ import annotations

from tests.test_voice import FakeBrain, make


async def test_reads_back_this_rooms_last_question_only(bus) -> None:  # type: ignore[no-untyped-def]
    brain = FakeBrain("Sunny.")
    pipe, _, _ = make(bus, brain)
    now = [1000.0]
    pipe._time = lambda: now[0]
    await pipe.handle_text("what's the weather like?", room="kitchen")
    out = await pipe.handle_text("Basil, what did I just ask?", room="kitchen")
    assert out.reply == 'You asked, "what\'s the weather like".' and out.handled_by == "command"
    assert len(brain.asked) == 1
    other = await pipe.handle_text("what did I ask", room="office")
    assert other.reply.startswith("I haven't heard a question")
    now[0] += 121
    late = await pipe.handle_text("what was my question", room="kitchen")
    assert late.reply.startswith("I haven't heard a question")
    assert (await pipe.handle_text("say that again", room="kitchen")).reply == "I haven't said anything yet."


async def test_room_talk_that_got_no_reply_is_not_read_back(bus) -> None:  # type: ignore[no-untyped-def]
    brain = FakeBrain("Sunny.")
    pipe, _, _ = make(bus, brain)
    await pipe.handle_text("what's the weather like")
    brain.reply = "[silent]"
    assert (await pipe.handle_text("and then the other guy left")).handled_by == "ignored"
    assert "weather" in (await pipe.handle_text("what did I just ask")).reply
