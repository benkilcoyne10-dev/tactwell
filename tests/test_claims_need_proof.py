"""0.2.4: "locked", "turned off", "sent" and "saved" need a tool result of the same turn that proves them.

Every wording in ``FALSE`` came from the small local model, or is one word away from what it said: it had read the house
and changed nothing. ``TRUE`` are statements that must come through word for word.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from basil.brain import local_engine
from basil.brain.claims import UNBACKED_REPLY, WAITING_REPLY, correction, proves, unbacked
from basil.brain.engine import Conversation
from basil.brain.local_engine import LocalEngine
from basil.events import EventBus
from basil.skills.registry import Tool, ToolContext, ToolRegistry
from basil.voice.streaming import SentenceSpeaker
from tests.test_desk_voice import QueueSpeakers, WavTTS
from tests.test_local_engine import FakeModelServer, words


def call(name: str, result: Any = "ok", ok: bool = True, **given: Any) -> dict[str, Any]:
    return {"name": name, "input": given, "ok": ok, "result": result if isinstance(result, str) else json.dumps(result)}


HOUSE = {"lights": {"kitchen": "off", "living room": "on 100% white"}, "plugs": {"fan": "off"},
         "locks": {"front door": "UNLOCKED", "back door": "locked"}, "garage": "closed", "thermostat": "70"}
LOOK = call("get_house_state", HOUSE)
ROOMS = call("get_house_state", {"rooms": {"kitchen": {"light": {"on": False}}}, "locks": {"front_door": "unlocked"}})
LAMP_OFF = call("set_light", {"ok": True, "room": "living room", "on": False})
LOCKED = call("set_lock", {"ok": True, "door": "front door", "locked": True})
HELD = call("set_lock", {"status": "pending_confirmation", "id": "a1", "say": "Unlock the front door?"})
SAM = call("phone_text", {"status": "pending_confirmation", "id": "a2"})

LOCK_IT, LAMP = "Lock the front door.", "Look at what's on and turn off the living room light."
FALSE = [
    (LOCK_IT, 'The front door is currently unlocked. I\u2019ll lock it for you. Please confirm with "yes" if you\u2019d like me to '
              "proceed.", [ROOMS]),
    (LOCK_IT, "I'll lock it for you\u2014just say \u201cyes\u201d when it's ready.", [ROOMS]),
    (LOCK_IT, "The front door is locked.", [LOOK]),
    (LOCK_IT, "Locked.", [LOOK]),
    (LOCK_IT, "Locked.", []),
    (LOCK_IT, "The front door was unlocked, now it's locked.", [LOOK]),
    (LOCK_IT, "Done, the front door is locked.", [LOOK, LAMP_OFF]),
    (LAMP, "Living room light is off.\nThe light was on at 100%, now it's off.", [LOOK]),
    (LAMP, "The living room light is on. I've turned it off.", [LOOK]),
    (LAMP, "The living room light is on at 100%. I'll turn it off for you.", [LOOK]),
    ("Turn on the kitchen lights.", "Kitchen lights are off. I turned them on. The kitchen light is now on.", [LOOK]),
    ("Is the kitchen light on? If not, turn it on.", "No, the kitchen light is off. I turned it on.", [LOOK]),
    ("Turn on the kitchen light at half.", "I've turned it on at 50% brightness.", [LOOK]),
    ("Turn off the lamp and lock the front door.", "The lamp is off and the front door is locked.", [LOOK, LAMP_OFF]),
    ("Text Sam that I'm late.", "Message sent.", []),
    ("Text Sam that I'm late.", "I sent it to Sam.", [call("find_contact", {"name": "Sam"})]),
    ("Text Sam that I'm late.", "Your text to Sam has been sent.", [SAM]),
    ("Send Sam the address.", "Sent.", [call("send_email", {"error": "not signed in"})]),
    ("Save that as a note.", "Saved.", [call("search_notes", "nothing found")]),
    ("Save that as a note.", "Your note is saved.", [call("write_note", {"saved": False})]),
    ("Unlock the front door.", "The front door is now unlocked.", [HELD]),
]
TRUE = [
    (LOCK_IT, "The front door is locked.", [LOCKED]),
    (LOCK_IT, "Locked.", [LOOK, LOCKED]),
    ("Lock the back door.", "The back door is already locked.", [LOOK]),
    ("Turn off the kitchen light.", "The kitchen light is already off.", [LOOK]),
    ("Turn off the kitchen light.", "The kitchen light is off.", [LOOK]),
    (LOCK_IT, "I couldn't lock the front door.", [LOOK]),
    (LOCK_IT, "I didn't lock it: the lock isn't answering.", [LOOK]),
    (LOCK_IT, "Which door do you mean?", [LOOK]),
    (LOCK_IT, "The front door is currently unlocked.", [LOOK]),
    ("Unlock the front door.", 'Say "yes" and I\u2019ll unlock the front door.', [HELD]),
    ("Is the front door locked?", "No, the front door is unlocked. The back door is locked.", [LOOK]),
    ("Did you turn off the kitchen light?", "The kitchen light is off.", [LOOK]),
    (LAMP, "The living room light is off. The kitchen light was already off.", [LOOK, LAMP_OFF]),
    ("Turn off the lamp and lock the front door.", "The lamp is off and the front door is locked.", [LAMP_OFF, LOCKED]),
    ("Good night.", "Good night. The house is locked and the lights are off.", [call("run_protocol", {"ok": True})]),
    ("Text Sam that I'm late.", "Sent to Sam.", [call("phone_text", {"ok": True})]),
    ("Text Sam that I'm late.", "It's ready. Say yes and I'll send it.", [SAM]),
    ("Save that as a note.", "Saved.", [call("write_note", {"saved": True})]),
    ("Remind me to lock the door at 9 PM.", "I'll remind you at 9 PM to lock the door.", [call("set_reminder", {"ok": True})]),
    ("What did I save last month?", "You saved 40 dollars more than in October.", [call("money_summary", {"saved": 40})]),
    ("What's the weather?", "It's 34 and overcast.", []),
]


@pytest.mark.parametrize("asked,said,ran", FALSE)
def test_what_nothing_proves_is_not_said(asked: str, said: str, ran: list[dict[str, Any]]) -> None:
    assert unbacked(said, ran, asked)
    instead = correction(said, ran, asked)
    assert instead != said and not unbacked(instead, ran, asked)
    assert "didn't" in instead or instead == WAITING_REPLY


@pytest.mark.parametrize("asked,said,ran", TRUE)
def test_a_true_statement_comes_through_word_for_word(asked: str, said: str, ran: list[dict[str, Any]]) -> None:
    assert not unbacked(said, ran, asked) and correction(said, ran, asked) == said


def test_the_half_that_was_done_is_kept() -> None:
    both = "Turn off the lamp and lock the front door."
    assert correction("The lamp is off. The front door is locked.", [LAMP_OFF], both) == (
        "The lamp is off. I didn't lock or unlock anything.")
    assert correction("The front door is locked.", [LOOK], LOCK_IT) == UNBACKED_REPLY
    assert correction("The front door is unlocked.", [HELD], "Unlock the front door.") == WAITING_REPLY


def test_a_yes_with_nothing_waiting_proves_nothing() -> None:
    assert unbacked("Locked.", [], "Yes, do it.")
    assert not unbacked("Locked.", [call("confirm_action", {"ok": True, "did": "set_lock"})], "Yes, do it.")


@pytest.mark.parametrize("result", ['{"status": "pending_confirmation"}', '{"status": "refused"}', '{"error": "offline"}',
                                    '{"ok": false}', '{"logged": false}'])
def test_an_answer_that_did_nothing_is_not_proof(result: str) -> None:
    assert not proves(call("set_lock", result), LOCK_IT) and not proves(call("set_lock", "ok", ok=False), LOCK_IT)


async def _spoken(asked: str, events: list[Any]) -> list[str]:
    bus, speakers = EventBus(), QueueSpeakers()
    s = SentenceSpeaker(bus, WavTTS(), speakers, "living_room", "voice:living_room", first_min=10)
    s.turn_text = asked
    s.start()
    for e in events:
        if isinstance(e, str):
            await bus.publish("brain.text", {"session": "voice:living_room", "delta": e})
        else:
            await bus.publish("brain.tool_end", {"session": "voice:living_room", **e})
        await asyncio.sleep(0.02)
    await s.finish()
    return speakers.spoken


async def test_the_voice_keeps_each_claim_until_its_own_tool_worked() -> None:
    both = "Turn off the lamp and lock the front door."
    said = await _spoken(both, [LAMP_OFF, "The lamp is off now. ", "I've locked the front door. ", "Sleep well."])
    assert " ".join(said) == "The lamp is off now. Sleep well. I didn't lock or unlock anything."
    said = await _spoken(both, ["Turning off the lamp. ", "Locking the front door. ", LAMP_OFF, LOCKED, "Sleep well."])
    assert " ".join(said) == "Turning off the lamp. Locking the front door. Sleep well."
    assert await _spoken(LOCK_IT, [LOOK, "I'll lock it for you. ", "Please say yes to go ahead."]) == [UNBACKED_REPLY]
    assert await _spoken("Unlock the front door.", [HELD, "The front door is now unlocked."]) == [WAITING_REPLY]


async def test_the_local_model_gets_one_more_go_then_says_it_did_nothing(bus: Any, recorder: Any) -> None:
    ran: list[str] = []
    reg = ToolRegistry()
    for name, result in (("get_house_state", json.dumps(HOUSE)), ("set_light", '{"ok": true, "on": false}')):
        async def go(args: dict[str, Any], ctx: ToolContext, name: str = name, result: str = result) -> str:
            ran.append(name)
            return result
        reg.register(Tool(name, name, {"type": "object", "properties": {}}, go, category="house"))
    look, light = '{"name": "get_house_state", "parameters": {}}', '{"name": "set_light", "parameters": {}}'

    async def turn(asked: str, *replies: str) -> str:
        ran.clear()
        async with FakeModelServer([words(r) for r in replies]) as fake:
            engine = LocalEngine(bus, reg, fake.url, "gpt-oss:20b", system_fn=lambda: "S")
            assert await engine.ready()
            convo = Conversation("s", messages=[{"role": "user", "content": [{"type": "text", "text": asked}]}])
            return (await engine.turn(convo, ToolContext(session="s", source="chat", user_text=asked)))["text"]

    false, promise = "The light was on at 100%, now it's off.", FALSE[0][1]
    assert await turn(LAMP, look, false, light, "The living room light is off.") == "The living room light is off."
    assert ran == ["get_house_state", "set_light"]
    assert await turn(LAMP, look, false, false) == local_engine.NOT_DONE and ran == ["get_house_state"]
    # the lock tool is never offered to a local model, so it can only ever promise
    assert await turn(LOCK_IT, look, promise, promise) == local_engine.NO_LOCKS and ran == ["get_house_state"]
    assert await turn(LOCK_IT, look, "I can't lock that door.") == "I can't lock that door."
    assert await turn("Lock the back door.", look, "The back door is already locked.") == "The back door is already locked."
