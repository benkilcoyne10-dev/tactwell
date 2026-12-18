"""Waking on the chosen name with or without "hey" (basil/voice/byname.py). No sound, no model."""
from __future__ import annotations

import pytest

from basil import brand
from basil.events import EventBus
from basil.security import ConfirmationManager
from basil.voice.byname import NameWakeMatcher
from basil.voice.pipeline import VoicePipeline
from tests.test_barge_in import FakeSpeakers


def woke(name: str, words: str) -> tuple[bool, str]:
    brand.set_assistant(name)
    return NameWakeMatcher(name).match(words)


@pytest.mark.parametrize("name,words,asked", [
    ("Juniper", "Juniper is the door locked?", "is the door locked?"),  # the "hey" cut off by the mic
    ("Juniper", "Juniper turn off the kitchen lights.", "turn off the kitchen lights."),
    ("Juniper", "Hey Juniper, what time is it?", "what time is it?"),
    ("Juniper", "Um, Juniper, set a timer for ten minutes.", "set a timer for ten minutes."),
    ("Juniper", "Juniper... um, what's the weather tomorrow?", "what's the weather tomorrow?"),
    ("Juniper", "Hold on. Juniper, pause the music.", "pause the music."),
    ("Juniper", "Lights off, Juniper.", "Lights off"),
    ("Juniper", "What time is it Juniper?", "What time is it"),
    ("Juniper", "Can you check that, hey Juniper?", "Can you check that"),
    ("Juniper", "Junipur add milk to the shopping list.", "add milk to the shopping list."),  # heard wrong
    ("Juniper", "Juni per, can you turn the fan off?", "can you turn the fan off?"),
    ("Doctor Fern", "Dr. Fern, dim the bedroom lights.", "dim the bedroom lights."),
    ("Captain Nova", "Captain Nova will it snow this weekend?", "will it snow this weekend?"),
    ("Sage", "Sage what's on my calendar today?", "what's on my calendar today?"),
    ("Rose", "Rows what's the weather tomorrow?", "what's the weather tomorrow?"),
])
def test_a_request_wakes_with_and_without_hey(name: str, words: str, asked: str) -> None:
    assert woke(name, words) == (True, asked)


@pytest.mark.parametrize("words", ["Hey Juniper.", "Juniper?"])
def test_the_name_alone_wakes_for_the_question_next(words: str) -> None:
    assert woke("Juniper", words) == (True, "")


@pytest.mark.parametrize("name,words", [
    ("Juniper", "Juniper said the porch light was on all night."),
    ("Juniper", "Juniper is coming over at six."),
    ("Juniper", "Juniper is my neighbor from across the street."),
    ("Juniper", "Juniper's bike is in the driveway."),
    ("Juniper", "Juniper turned off the kitchen lights already."),
    ("Juniper", "Where is Juniper?"),
    ("Juniper", "Text Juniper that I'm running late."),
    ("Juniper", "Juniper Falls is on at eight tonight."),  # a show
    ("Juniper", "Hey Juniper, the stars are falling down."),  # a song
    ("Juniper", "Juniper, Juniper, where did you go?"),
    ("Juniper", "Message from Dana: Juniper, can you pick up milk on the way home?"),  # read out
    ("Juniper", "It says, \"Juniper, turn the oven off at five.\""),
    ("Juniper", "Juniper, sit."),  # a dog
    ("Juniper", "Hey Juniper, good dog!"),
    ("Juniper", "Juniper, put your shoes on."),  # a child
    ("Juniper", "Hey Juniper, how was school?"),
    ("Jack", "Jack up the car before you change the tire."),
    ("Max", "Max out the volume on the TV for the game."),
    ("Dash", "Did Dash call back?"),
    ("Juniper", "Hey Jennifer, can you grab the door?"),  # someone else
])
def test_talk_about_or_to_someone_else_does_not_wake(name: str, words: str) -> None:
    heard_it, _rest = woke(name, words)
    assert not heard_it, words


@pytest.mark.parametrize("words", ["Jack, yes.", "Hey Jack, yes.", "Jack. Okay.", "Jack, go ahead."])
def test_a_bare_yes_never_wakes(words: str) -> None:
    assert not woke("Jack", words)[0], words


def test_talk_about_the_name_is_a_mention() -> None:
    brand.set_assistant("Juniper")
    matcher = NameWakeMatcher("Juniper")
    assert matcher.mentions("I told Juniper about the party") and not matcher.mentions("Juniper, lights off")


async def test_a_passing_name_and_yes_sends_nothing() -> None:
    """A text waits for the user's yes; "Jack, yes." said to a child in the room must not send it."""
    brand.set_assistant("Jack")
    ran: list[int] = []

    async def send() -> dict:
        ran.append(1)
        return {"status": "done"}

    confirmations = ConfirmationManager("")
    confirmations.request("phone_text", "text Sam: on my way", {}, send, turn_id=3, session="voice:living_room")
    bus = EventBus()
    pipe = VoicePipeline(bus, None, None, None, FakeSpeakers(bus), confirmations=confirmations,
                         wake=NameWakeMatcher("Jack"))
    out = await pipe.handle_text("Jack, yes.", "living_room", require_wake=True, speak=False)
    assert out.handled_by == "ignored" and ran == [] and len(confirmations.list_pending()) == 1


async def test_a_wake_by_name_runs_nothing_by_itself() -> None:
    """The wake hands the request on; an unlock still waits for its own confirmation."""
    brand.set_assistant("Juniper")
    ran: list[str] = []

    async def unlock() -> dict:
        ran.append("unlocked")
        return {"status": "done"}

    confirmations = ConfirmationManager("")
    confirmations.request("unlock", "unlock the front door", {"door": "front"}, unlock, turn_id=1,
                          session="voice:living_room")
    bus = EventBus()
    pipe = VoicePipeline(bus, None, None, None, FakeSpeakers(bus), confirmations=confirmations,
                         wake=NameWakeMatcher("Juniper"))
    asked: list[str] = []

    async def answered(_turn: object, _heard: str, command: str, *_rest: object) -> object:
        asked.append(command)
        from basil.voice.pipeline import VoiceResult
        return VoiceResult(command, "", "brain")

    pipe._answered = answered  # type: ignore[method-assign]
    await pipe.handle_text("Juniper unlock the front door", "living_room", require_wake=True, speak=False)
    await pipe.handle_text("Juniper, yes.", "living_room", require_wake=True, speak=False)
    assert asked == ["unlock the front door"] and ran == [] and len(confirmations.list_pending()) == 1
