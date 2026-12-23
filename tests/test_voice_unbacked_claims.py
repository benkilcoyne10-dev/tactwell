"""No spoken "done" without a tool result (Dec 7, fix list item 3).

Dec 7, DNS out: the local model answered a voice ask with "Opening a fresh Google Docs tab", and no tool had run. Before
anything is spoken, a reply that says it opened, sent, set, turned on, played or unlocked something, when no tool
succeeded this turn, is held back and logged, and Basil says "I didn't do that, something went wrong." instead.
Same check for both engines: it sits in the voice path, not in either brain.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from basil.brain.claims import UNBACKED_REPLY, claims_action
from basil.events import EventBus
from basil.voice.pipeline import VoicePipeline
from basil.voice.streaming import SentenceSpeaker
from tests.test_desk_voice import Heard, QueueSpeakers, WavTTS

SESSION, ROOM = "voice:living_room", "living_room"

CLAIMS = [
    "Opening a fresh Google Docs tab.",
    "Sure, opening a fresh Google Docs tab for you now.",
    "I've sent the email to Sam.",
    "I sent it.",
    "Done.",
    "All set!",
    "Turning on the kitchen lights.",
    "I turned off the lamp.",
    "Playing your focus playlist on the speaker.",
    "The front door is now unlocked.",
    "I unlocked the front door.",
    "Okay, setting a timer for ten minutes.",
    "Your reminder is set for 3:30 PM.",
    "I've added milk to your list.",
]
NOT_CLAIMS = [
    "It's 34 and overcast.",
    "You have three meetings today, the first at 9.",
    "I can't open Google Docs while the internet is down.",
    "The sun set at 5:12 tonight.",
    "Do you want me to turn on the lights?",
    "I'll need the internet for that.",
    "I'm offline, so no email, Docs or Spotify. Lights, timers and reminders still work.",
    "I didn't do that, something went wrong.",
]


@pytest.mark.parametrize("line", CLAIMS)
def test_a_claimed_action_is_recognised(line: str) -> None:
    assert claims_action(line)


@pytest.mark.parametrize("line", NOT_CLAIMS)
def test_plain_answers_are_not_claims(line: str) -> None:
    assert not claims_action(line)


async def _stream(bus: EventBus, text: str) -> None:
    for i in range(0, len(text), 9):
        await bus.publish("brain.text", {"session": SESSION, "delta": text[i:i + 9]})


@pytest.mark.asyncio
async def test_todays_google_docs_turn_is_never_spoken() -> None:
    bus, speakers = EventBus(), QueueSpeakers()
    s = SentenceSpeaker(bus, WavTTS(), speakers, ROOM, SESSION).start()
    await _stream(bus, "Opening a fresh Google Docs tab for you now. It should pop up on the desk screen.")
    await s.finish()
    assert speakers.spoken == [UNBACKED_REPLY] and s.blocked


@pytest.mark.asyncio
async def test_a_failed_tool_doesnt_back_a_claim() -> None:
    bus, speakers = EventBus(), QueueSpeakers()
    s = SentenceSpeaker(bus, WavTTS(), speakers, ROOM, SESSION).start()
    await bus.publish("brain.tool_end", {"session": SESSION, "name": "set_light", "ok": False})
    await _stream(bus, "I turned on the kitchen lights.")
    await s.finish()
    assert speakers.spoken == [UNBACKED_REPLY]


@pytest.mark.asyncio
async def test_a_claim_after_a_tool_that_worked_is_spoken() -> None:
    bus, speakers = EventBus(), QueueSpeakers()
    s = SentenceSpeaker(bus, WavTTS(), speakers, ROOM, SESSION).start()
    await bus.publish("brain.tool_end", {"session": SESSION, "name": "set_light", "ok": True})
    await _stream(bus, "I turned on the kitchen lights.")
    await s.finish()
    assert speakers.spoken == ["I turned on the kitchen lights."] and not s.blocked


@pytest.mark.asyncio
@pytest.mark.parametrize("asked, spoken", [
    ("turn on the kitchen lights", UNBACKED_REPLY),  # Dec 22: it read the house state and said it was done
    ("can you turn on the kitchen lights?", UNBACKED_REPLY),
    ("Is the kitchen light on? If not, turn it on.", UNBACKED_REPLY),
    ("check the house and turn on the kitchen lights", UNBACKED_REPLY),
    ("did you lock up and turn off the lights?", "The kitchen lights are now on."),
    ("are the kitchen lights on?", "The kitchen lights are now on."),  # a question: the look is what backs it
    ("remind me what the kitchen lights are doing", "The kitchen lights are now on."),
])
async def test_a_look_backs_an_answer_but_not_a_change(asked: str, spoken: str) -> None:
    bus, speakers = EventBus(), QueueSpeakers()
    s = SentenceSpeaker(bus, WavTTS(), speakers, ROOM, SESSION)
    s.turn_text = asked
    s.start()
    await bus.publish("brain.tool_end", {"session": SESSION, "name": "get_house_state", "ok": True})
    await _stream(bus, "The kitchen lights are now on.")
    await s.finish()
    assert speakers.spoken == [spoken]
    pipe, one_shot = _pipe(Brain("The kitchen lights are now on.", [{"name": "get_house_state", "ok": True}]))
    await pipe.handle_text(asked, room=ROOM)
    assert one_shot.spoken == [spoken]


@pytest.mark.asyncio
async def test_a_preamble_waits_for_its_tool_and_keeps_its_place() -> None:
    """Claude often says what it's about to do, then calls the tool: held, then spoken in order once it works."""
    bus, speakers = EventBus(), QueueSpeakers()
    s = SentenceSpeaker(bus, WavTTS(), speakers, ROOM, SESSION, first_min=10).start()
    await _stream(bus, "Turning on the kitchen lights. ")
    await bus.publish("brain.tool_end", {"session": SESSION, "name": "set_light", "ok": True})
    await _stream(bus, "They're at full brightness.")
    await s.finish()
    assert " ".join(speakers.spoken) == "Turning on the kitchen lights. They're at full brightness."


@pytest.mark.asyncio
async def test_another_sessions_tool_doesnt_back_this_one() -> None:
    bus, speakers = EventBus(), QueueSpeakers()
    s = SentenceSpeaker(bus, WavTTS(), speakers, ROOM, SESSION).start()
    await bus.publish("brain.tool_end", {"session": "voice:office", "name": "set_light", "ok": True})
    await _stream(bus, "I turned on the kitchen lights.")
    await s.finish()
    assert speakers.spoken == [UNBACKED_REPLY]


@pytest.mark.asyncio
async def test_a_plain_answer_streams_as_before() -> None:
    bus, speakers = EventBus(), QueueSpeakers()
    s = SentenceSpeaker(bus, WavTTS(), speakers, ROOM, SESSION).start()
    await _stream(bus, "It's 34 and overcast. Rain after four.")
    await s.finish()
    assert " ".join(speakers.spoken) == "It's 34 and overcast. Rain after four." and not s.blocked


class Brain:
    """A brain that answers in one piece (a speaker that can't queue clips: the whole reply is said at once)."""

    available = True

    def __init__(self, text: str, tool_calls: list[dict[str, Any]] | None = None) -> None:
        self.text, self.tool_calls = text, tool_calls or []

    async def ask(self, text: str, session: str, source: str, room: str) -> Any:
        return SimpleNamespace(text=self.text, tool_calls=self.tool_calls)


class OneShotSpeakers(QueueSpeakers):
    supports_queue = False


def _pipe(brain: Any) -> tuple[VoicePipeline, OneShotSpeakers]:
    speakers = OneShotSpeakers()
    return VoicePipeline(EventBus(), brain, Heard(""), WavTTS(), speakers), speakers


@pytest.mark.asyncio
async def test_a_whole_reply_claiming_an_action_with_no_tool_isnt_said() -> None:
    pipe, speakers = _pipe(Brain("Opening a fresh Google Docs tab."))
    result = await pipe.handle_text("open a new google doc", room=ROOM)
    assert speakers.spoken == [UNBACKED_REPLY] and result.reply == UNBACKED_REPLY


@pytest.mark.asyncio
async def test_a_whole_reply_backed_by_a_tool_is_said() -> None:
    pipe, speakers = _pipe(Brain("I turned on the kitchen lights.", [{"name": "set_light", "ok": True}]))
    await pipe.handle_text("turn on the kitchen lights", room=ROOM)
    assert speakers.spoken == ["I turned on the kitchen lights."]


@pytest.mark.asyncio
async def test_an_empty_reply_with_no_tool_is_not_turned_into_done() -> None:
    pipe, speakers = _pipe(Brain(""))
    await pipe.handle_text("open a new google doc", room=ROOM)
    assert "Done." not in speakers.spoken
    pipe, speakers = _pipe(Brain("", [{"name": "set_timer", "ok": True}]))
    await pipe.handle_text("set a timer for ten minutes", room=ROOM)
    assert speakers.spoken == ["Done."]  # a tool worked and the model said nothing: "Done." is true


@pytest.mark.asyncio
async def test_twenty_offline_cloud_asks_speak_no_unbacked_claim() -> None:
    """The finding's own check: 20 cloud asks answered with made-up actions, 0 spoken."""
    made_up = ["Opening a fresh Google Docs tab.", "I've sent the email.", "Playing your playlist on Spotify.",
               "I've added that to your calendar.", "Done."]
    spoken: list[str] = []
    for i in range(20):
        pipe, speakers = _pipe(Brain(made_up[i % len(made_up)]))
        await pipe.handle_text(f"cloud ask {i}", room=ROOM)
        spoken += speakers.spoken
    assert spoken and all(line == UNBACKED_REPLY for line in spoken)
