"""No working out loud: scratch text written before a tool call never reaches the reply, the HUD or the voice."""
from __future__ import annotations

from basil.brain import Brain, build_system_prompt
from basil.brain.engine import is_talk, is_working
from basil.skills.registry import ToolRegistry, obj_schema
from tests.conftest import FakeAnthropic, Recorder, text_message, tool_message


def reg() -> ToolRegistry:
    r = ToolRegistry()

    @r.add("calendar_events", "Calendar", obj_schema({"offset_days": {"type": "integer"}}))
    async def calendar_events(args, ctx):  # type: ignore[no-untyped-def]
        return "[]"

    return r


async def test_the_live_case_from_nov_27(settings, bus) -> None:  # type: ignore[no-untyped-def]
    """'Monday is Nov 30, so offset 3.Monday's quiet' is working out loud, not an answer."""
    rec = Recorder(bus, "brain.*")
    client = FakeAnthropic([
        tool_message(("t1", "calendar_events", {"offset_days": 3}), text="Monday is Nov 30, so offset 3."),
        text_message("Monday's quiet: nothing on the calendar."),
    ])
    reply = await Brain(settings, reg(), bus, client=client).ask("what's Monday look like?", session="zz-test-wol",
                                                                 source="voice")
    assert reply.text == "Monday's quiet: nothing on the calendar."
    spoken = "".join(e["delta"] for e in rec.of("brain.text"))  # the voice speaks exactly these deltas
    assert "offset" not in spoken and spoken.strip() == reply.text
    assert rec.of("brain.working")[0]["text"] == "Monday is Nov 30, so offset 3."


async def test_talk_before_a_tool_stays_and_never_glues(settings, bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus, "brain.text")
    client = FakeAnthropic([
        tool_message(("t1", "calendar_events", {}), text="One sec, I'm looking at your Monday."),
        text_message("Monday's quiet."),
    ])
    reply = await Brain(settings, reg(), bus, client=client).ask("Monday?", session="zz-test-wol")
    assert reply.text == "One sec, I'm looking at your Monday. Monday's quiet."
    assert "".join(e["delta"] for e in rec.of("brain.text")) == reply.text


async def test_a_plain_answer_with_numbers_is_never_dropped(settings, bus) -> None:  # type: ignore[no-untyped-def]
    client = FakeAnthropic([text_message("Your layover is 3 h 8 min, so 188 minutes.")])
    reply = await Brain(settings, reg(), bus, client=client).ask("layover?", session="zz-test-wol")
    assert reply.text == "Your layover is 3 h 8 min, so 188 minutes."  # no tool call follows: it's the answer


async def test_long_talk_streams_before_the_message_ends(settings, bus) -> None:  # type: ignore[no-untyped-def]
    rec = Recorder(bus, "brain.text")
    long = ("Tonight is clear and cold, with the wind dropping after sunset and a low around nine degrees. "
            "Tomorrow warms up a little, and the roads should be dry for the drive.")
    client = FakeAnthropic([text_message(long)])
    await Brain(settings, reg(), bus, client=client).ask("weather?", session="zz-test-wol")
    deltas = [e["delta"] for e in rec.of("brain.text")]
    assert len(deltas) == 2 and "".join(deltas) == long  # the fake streams it in halves; both went out live


def test_the_detector() -> None:
    for scratch in ("Monday is Nov 30, so offset 3.", "offset_days=3", "30 - 27 = 3", "event id: 7f3a9c0b12de44",
                    '{"offset_days": 3}', "That's 3."):
        assert is_working(scratch), scratch
    for talk in ("Checking both.", "One sec, I'm looking at your Monday.", "Monday's quiet."):
        assert not is_working(talk), talk
    assert not is_talk("Monday's quiet.")  # too short to know yet: held to the end of the message
    assert is_talk("Tonight is clear and cold, with the wind dropping after sunset and a low around nine.")


def test_the_persona_says_so() -> None:
    assert "Don't work out loud" in build_system_prompt("the user", "")
