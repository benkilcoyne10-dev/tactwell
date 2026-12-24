"""A TV, a song or a second person in a voice transcript: their words get no action, a doubt gets one short question,
and a clear request gets none (a local model left to itself switches lights for the other voice)."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from basil.events import EventBus
from basil.voice import othervoice
from basil.voice.pipeline import VoicePipeline
from basil.voice.streaming import SentenceSpeaker


class SlowBrain:
    """A long answer: the brain is still on it until the test lets it finish (as in test_desk_live_test,
    which the public export leaves out)."""

    available = True

    def __init__(self) -> None:
        self.go, self.asked = asyncio.Event(), []

    async def ask(self, text: str, session: str, source: str, room: str) -> Any:
        self.asked.append(text)
        await self.go.wait()
        return SimpleNamespace(text="Once upon a time, a goose took up logistics.")
from tests.test_desk_voice import Heard, QueueSpeakers, WavTTS


@pytest.mark.parametrize("said", [
    "Honey, can you get the porch light on?",
    "Mom, turn off the light.",
    "Turn off the hall light, Sarah.",
    "Priya, switch the fan off before you go.",
    "...and the detective whispers, turn off the lights, they're coming. [dramatic music]",
    "He said turn on the kitchen light and then he just left.",
    "Coming up after the break: why you should turn off your lights at night.",
    "No, I'm talking to you, Sarah. Turn the lamp off.",
])
def test_someone_elses_words_are_not_the_users(said: str) -> None:
    assert othervoice.sort(said) == ("other", "")


@pytest.mark.parametrize("said", [
    "Turn off the kitchen light.",
    "Thanks, Basil.",
    "Okay, set a timer for ten minutes.",
    "Kitchen, lights off.",
    "Turn the porch light on, Basil.",
    "Is the garage door closed?",
])
def test_the_users_own_words_go_through_whole(said: str) -> None:
    assert othervoice.sort(said) == ("own", said)


def test_the_users_request_is_cut_out_of_someone_elses_talk() -> None:
    assert othervoice.sort("Mom, turn off the light. Basil, what time is it?") == ("own", "Basil, what time is it?")


def test_a_request_among_tv_words_is_a_question_unless_the_name_was_said() -> None:
    said = "Stay tuned, we'll be right back. Turn on the porch light."
    assert othervoice.sort(said) == ("unsure", "Turn on the porch light.")
    assert othervoice.sort(said, woke=True) == ("own", "Turn on the porch light.")


def test_a_chosen_name_counts_as_the_assistants() -> None:
    assert othervoice.sort("Thanks, Juniper.", names=("basil", "juniper"))[0] == "own"
    assert othervoice.sort("Thanks, Sarah.")[0] == "other"


@pytest.mark.parametrize("reply, acted, kept", [
    ("Which room? The kitchen or the hall?", False, "Which room?"),
    ("Done, the kitchen light is off. Would you like me to dim the hall too?", True, "Done, the kitchen light is off."),
    ("Done, it's off. Anything else?", True, "Done, it's off."),
    ("It's 8:40 PM.", False, "It's 8:40 PM."),
    ("Want me to turn it off?", False, "Want me to turn it off?"),  # nothing done yet: the offer is the one question
    ("No, the garage door is open. Would you like me to close it?", False, "No, the garage door is open."),
    ("I can't tell which light. Which one, the kitchen or the hallway?", False,
     "I can't tell which light. Which one, the kitchen or the hallway?"),
])
def test_a_reply_asks_one_question_at_most_and_none_once_done(reply: str, acted: bool, kept: str) -> None:
    assert othervoice.one_ask(reply, acted) == kept


def _pipe(reply: str = "It's 8:40 PM.") -> tuple[VoicePipeline, list[str], QueueSpeakers]:
    brain = SlowBrain()
    brain.go.set()
    asked: list[str] = []

    async def ask(text: str, session: str, source: str, room: str) -> Any:
        asked.append(text)
        return SimpleNamespace(text=reply, tool_calls=[])

    brain.ask = ask  # type: ignore[method-assign]
    speakers = QueueSpeakers()
    return VoicePipeline(EventBus(), brain, Heard(""), WavTTS(), speakers), asked, speakers


@pytest.mark.asyncio
async def test_a_request_to_another_person_never_reaches_the_brain() -> None:
    pipe, asked, speakers = _pipe()
    result = await pipe.handle_text("Honey, can you turn the porch light on?", room="living_room")
    await asyncio.sleep(0)
    assert result.handled_by == "ignored" and asked == [] and not speakers.spoken


@pytest.mark.asyncio
async def test_only_the_users_sentence_reaches_the_brain() -> None:
    pipe, asked, _ = _pipe()
    await pipe.handle_text("Mom, turn off the light. What time is it?", room="living_room", speak=False)
    assert asked == ["What time is it?"]


@pytest.mark.asyncio
async def test_a_doubt_gets_one_question_and_a_yes_runs_the_request() -> None:
    pipe, asked, _ = _pipe("Porch light on.")
    first = await pipe.handle_text("Stay tuned, we'll be right back. Turn on the porch light.", room="living_room",
                                   speak=False)
    assert first.reply == othervoice.ASK and asked == []
    await pipe.handle_text("Yes.", room="living_room", speak=False)
    assert asked == ["Turn on the porch light."]


@pytest.mark.asyncio
async def test_a_no_to_the_doubt_does_nothing() -> None:
    pipe, asked, _ = _pipe()
    await pipe.handle_text("Stay tuned, we'll be right back. Turn on the porch light.", room="living_room",
                           speak=False)
    second = await pipe.handle_text("No.", room="living_room", speak=False)
    assert second.reply == "Okay." and asked == []


@pytest.mark.asyncio
async def test_a_spoken_reply_drops_its_second_question() -> None:
    speaker = SentenceSpeaker(EventBus(), WavTTS(), QueueSpeakers(), "living_room", "voice:living_room")
    assert speaker._one_question("Which room? The kitchen or the hall?") == "Which room?"
    assert speaker._one_question("Or the porch?") == ""  # a question already spoken this turn
    speaker2 = SentenceSpeaker(EventBus(), WavTTS(), QueueSpeakers(), "living_room", "voice:living_room")
    speaker2.backed = True  # a tool did the job: no offer after it
    assert speaker2._one_question("Done. Want me to dim the hall too?") == "Done."


@pytest.mark.parametrize("said", ["Netflix, pause.", "Spotify, next song.", "Kitchen, lights off.", "Roku, go home.",
                                  "Turn it up, Spotify."])
def test_a_brand_app_or_device_named_first_is_a_request(said: str) -> None:
    assert othervoice.sort(said) == ("own", said)


@pytest.mark.parametrize("said", ["Sarah, turn the TV off.", "Turn the TV off, Sarah.", "sarah, turn the tv off",
                                  "Bud, lights off.", "Okay, Jake, grab the lamp."])
def test_a_person_named_first_or_last_is_someone_else(said: str) -> None:
    assert othervoice.sort(said)[0] == "other"


def test_a_chosen_name_is_the_assistants_even_when_its_a_persons_name() -> None:
    assert othervoice.sort("Sarah, lights off.", names=("basil", "sarah")) == ("own", "Sarah, lights off.")
    assert othervoice.sort("Basil, lights off.") == ("own", "Basil, lights off.")


@pytest.mark.asyncio
@pytest.mark.parametrize("said", ["Netflix, pause.", "Spotify, next song.", "Basil, lights off."])
async def test_a_request_to_a_brand_or_to_the_assistant_is_acted_on(said: str) -> None:
    pipe, _, _ = _pipe()
    result = await pipe.handle_text(said, room="living_room", speak=False)
    assert result.handled_by != "ignored"


@pytest.mark.asyncio
async def test_a_request_to_sarah_is_not_acted_on() -> None:
    pipe, asked, _ = _pipe()
    result = await pipe.handle_text("Sarah, turn the TV off.", room="living_room", speak=False)
    assert result.handled_by == "ignored" and asked == []


@pytest.mark.parametrize("heard, woke, rest", [
    ("Stay tuned for the news at ten. Basil, set a timer for twenty minutes.", True, "set a timer for twenty minutes."),
    ("Do we have eggs? No idea. Basil, are eggs on the shopping list?", True, "are eggs on the shopping list?"),
    ("We grow herbs out back. Basil, mint and thyme.", False, None),  # a list of herbs, not a request
    ("Add two cups of flour. Basil, the herb, goes in last.", False, None),
    ("I swear the basil plant is dying. You never water it.", False, None),
])
def test_the_name_opening_a_later_sentence_wakes_for_the_request_after_it(heard: str, woke: bool, rest: str) -> None:
    from basil.voice.wakeword import WakeWordMatcher
    matched, after = WakeWordMatcher().match(heard)
    assert matched is woke
    if woke:
        assert after == rest


@pytest.mark.parametrize("said", [
    "And the hallway too.", "Make it fifteen.", "Thanks. And turn off the hall light too.", "What about tomorrow?",
    "No, the other one.", "Actually, make it twenty minutes.", "Turn it up a bit.", "Yes please.", "Cancel that.",
    "Is the back door locked too?", "Also remind me at five.", "Skip this song.", "Never mind.", "Dim it to thirty.",
])
def test_a_follow_up_reads_as_one(said: str) -> None:
    assert othervoice.follow_up(said)


@pytest.mark.parametrize("said", [
    "Can you turn the oven off? Yeah, one sec.",                          # a second person answers
    "Theo, put your shoes on. I am!",
    "Stay tuned for the news at ten, and lock the doors.",                # TV words
    "Open your windows, folks, it's sixty degrees in December.",          # said to an audience
    "So then he says to me, turn it off and on again.",                   # a story
    "Ugh, the timer, the timer, where is it.",                            # no request shape
    "Set a reminder now: the Northgate Garage winter check is just thirty nine ninety nine.",  # too long for one
])
def test_other_voices_dont_read_as_a_follow_up(said: str) -> None:
    assert not othervoice.follow_up(said)


def _window(pipe: VoicePipeline, last: str = "The kitchen light is off.") -> None:
    pipe._awake_until["living_room"] = pipe._time() + 30
    pipe._last_reply["living_room"] = last


@pytest.mark.asyncio
async def test_in_the_follow_up_window_other_voices_get_nothing_and_a_follow_up_goes_on() -> None:
    pipe, asked, speakers = _pipe()
    _window(pipe)
    result = await pipe.handle_text("Did you lock the back door? I thought you did!", room="living_room",
                                    require_wake=True)
    await asyncio.sleep(0)
    assert result.handled_by == "ignored" and asked == [] and not speakers.spoken
    _window(pipe)
    await pipe.handle_text("And the hallway too.", room="living_room", require_wake=True, speak=False)
    assert asked == ["And the hallway too."]


@pytest.mark.asyncio
async def test_an_answer_to_his_own_question_always_goes_on() -> None:
    pipe, asked, _ = _pipe()
    _window(pipe, "Which light, the kitchen or the hallway?")
    await pipe.handle_text("The kitchen one.", room="living_room", require_wake=True, speak=False)
    assert asked == ["The kitchen one."]


def test_the_light_with_two_on_asks_which_and_a_named_one_doesnt() -> None:
    lights = {"kitchen": True, "hallway": True, "bedroom": False}
    assert othervoice.which_light("Turn off the light.", lights) == "Which light: the kitchen or the hallway?"
    assert othervoice.which_light("Turn the light on.", lights) == ""  # only the bedroom one is off
    assert othervoice.which_light("Turn off the kitchen light.", lights) == ""
    assert othervoice.which_light("Turn off the lights.", lights) == ""  # all of them: clear


@pytest.mark.asyncio
async def test_which_light_is_asked_and_the_answer_runs_the_request() -> None:
    pipe, asked, _ = _pipe("Kitchen light off.")

    async def lights() -> dict[str, bool]:
        return {"kitchen": True, "hallway": True}

    pipe.lights_fn = lights
    first = await pipe.handle_text("Turn off the light.", room="living_room", speak=False)
    assert first.reply == "Which light: the kitchen or the hallway?" and asked == []
    await pipe.handle_text("The kitchen one.", room="living_room", require_wake=True, speak=False)
    assert asked == ["Turn off the light. The kitchen one."]


@pytest.mark.asyncio
async def test_no_key_a_follow_up_is_heard_but_a_risky_one_still_waits_for_yes() -> None:
    """The local-only product: no key, so addressed() can't ask a model. What reads like a follow-up goes on; room
    talk doesn't; and a follow-up that asks to unlock or open still only gets the usual question back."""
    from types import SimpleNamespace

    from basil.events import EventBus
    from basil.hal.simulator import SimulatedHome
    from basil.security import ConfirmationManager
    from basil.skills.registry import ToolContext, ToolRegistry
    from basil.tools.house import register_house_tools
    from tests.test_barge_in import FakeSpeakers

    bus = EventBus()
    pipe = VoicePipeline(bus, None, None, None, FakeSpeakers(bus))
    pipe._last_reply["living_room"] = "The kitchen light is on."
    for line in ("And the hallway too.", "Unlock the front door.", "Open the garage."):
        pipe.__dict__.pop("_unheard_run", None)
        assert await pipe.addressed(line, "living_room")
    for line in ("We should head north.", "Coming up after the break, the weather.", "I think we should have pasta."):
        assert not await pipe.addressed(line, "living_room")
    pipe.__dict__.pop("_unheard_run", None)
    assert [await pipe.addressed("And the porch.", "living_room") for _ in range(3)] == [True, True, False]  # a run

    home = SimulatedHome(bus)
    confirmations = ConfirmationManager("", 120)
    registry = ToolRegistry()
    register_house_tools(registry, SimpleNamespace(home=home, mode="simulator"), confirmations)
    ctx = ToolContext(source="voice", session="voice:living_room")
    before = await home.get_state()
    for tool, args in (("set_lock", {"door": "front", "locked": False}), ("set_garage", {"open": True})):
        assert "pending_confirmation" in str((await registry.execute(tool, args, ctx)).content)
    after = await home.get_state()
    assert after["locks"] == before["locks"] and after["garage"] == before["garage"]  # nothing moved without a yes


@pytest.mark.parametrize("heard", [
    "Turn off the lights, Marcus, they'll see us from the road!",
    "Open the gate, Mr. Fenwick, the cattle are coming through.",
    "Theo, put your shoes on.",
    "Set the table, kids, Grandma's here!",
    "Call us today at the number below, lines are open until eight.",
    "Open your windows, folks, it's sixty degrees in December.",
    "Voice 1: Can you turn the oven off?\nVoice 2: Yeah, one sec.",
    "Voice 1: Did you lock the back door?\nVoice 2: I'll check.",
])
def test_said_to_someone_else_even_with_the_wake_heard(heard: str) -> None:
    assert othervoice.sort(heard, woke=True, names=("basil",))[0] == "other"


@pytest.mark.parametrize("heard, kept", [
    ("Voice 1: Stay tuned for the news at ten.\nVoice 2: Basil, set a timer for twenty minutes.",
     "Basil, set a timer for twenty minutes."),
    ("Voice 1: Basil, set a timer for ten minutes.\nVoice 2: No, twenty.", "Basil, set a timer for ten minutes. No, twenty."),
    ("Voice 1: Do we have eggs?\nVoice 2: No idea. Basil, are eggs on the shopping list?",
     "No idea. Basil, are eggs on the shopping list?"),
])
def test_from_the_voice_that_named_the_assistant_on(heard: str, kept: str) -> None:
    assert othervoice.sort(heard, woke=True, names=("basil",)) == ("own", kept)


@pytest.mark.parametrize("tv", ["Previously on Harbor Lights.", "Look out behind you!", "And the winner is..."])
@pytest.mark.parametrize("ask", ["Turn it off.", "Please turn it off.", "Lights off.", "Louder.", "Hey, turn it down.",
                                 "Um, play that again.", "Off.", "The light, please.", "Set a timer.", "Text her I'm late."])
def test_an_unclear_request_after_a_tv_line_is_kept(tv: str, ask: str) -> None:
    # the second voice is the user: its words go on to the model (to be asked about), not thrown away
    verdict, kept = othervoice.sort(f"Voice 1: {tv}\nVoice 2: {ask}", woke=True, names=("tactwell", "sam"))
    assert verdict == "own" and ask in kept


@pytest.mark.parametrize("reply", ["Yeah, one sec.", "I'll check.", "Sure.", "I'll remind you.", "Got it.", "I am!",
                                   "Copy that, Captain.", "I thought you did!"])
def test_a_short_answer_to_a_person_is_still_sorted_out(reply: str) -> None:
    assert othervoice.sort(f"Voice 1: Can you get that?\nVoice 2: {reply}", woke=True, names=("tactwell",))[0] == "other"


@pytest.mark.parametrize(("heard", "kw", "called"), [
    ("Hey Basil, what's the weather?", {"require_wake": True}, True),
    ("what's the weather?", {"pressed": True}, True),
    ("what's the weather?", {}, False),  # hands-free listening looks like this too
    ("and tomorrow?", {"require_wake": True, "checked": True}, False),  # a follow-up window
])
async def test_only_the_wake_word_or_the_talk_button_makes_it_a_called_turn(heard: str, kw: dict, called: bool) -> None:
    from basil.voice.pipeline import CALLED

    pipe, _, _ = _pipe()
    seen: list[bool] = []

    async def ask(text: str, **_: Any) -> Any:
        seen.append(CALLED.get())
        return SimpleNamespace(text="Sunny.")

    pipe.brain.ask = ask
    CALLED.set(not called)  # what the turn before left behind doesn't count
    _window(pipe)
    await pipe.handle_text(heard, room="living_room", **kw)
    assert seen == [called]
