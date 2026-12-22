"""The local mind asks for a number the user never said, and a tool call Ollama couldn't parse is tried again."""
from __future__ import annotations

from typing import Any

import pytest

from basil.brain import local_engine as le

TIMER = {"type": "object", "properties": {"minutes": {"type": "integer"}, "label": {"type": "string"}},
         "required": ["minutes"]}
HEAT = {"type": "object", "properties": {"temperature": {"type": "integer"}}, "required": ["temperature"]}


@pytest.mark.parametrize("said, schema, ask", [
    ("Set a timer.", TIMER, "How long?"),
    ("Set the heat.", HEAT, ""),  # only a length of time is asked for
    ("Make it warmer.", HEAT, ""),  # the number comes from the home as it is
    ("Turn the heat up a bit.", HEAT, ""),
    ("Set a timer for a few minutes.", TIMER, ""),
    ("Timer till noon.", TIMER, ""),
    ("Set a timer for twelve minutes.", TIMER, ""),
    ("Timer 10 minutes.", TIMER, ""),
    ("Set the heat to sixty eight.", HEAT, ""),
    ("Set a timer for half an hour.", TIMER, ""),
])
def test_a_required_number_nobody_said_is_asked_for(said: str, schema: dict, ask: str) -> None:
    call = {"name": "timer_set", "arguments": {"minutes": 10, "temperature": 70}}
    assert le.unsaid_number(call, schema, said) == ask


def test_an_optional_number_or_no_words_never_asks() -> None:
    schema = {"type": "object", "properties": {"brightness": {"type": "integer"}}, "required": []}
    assert le.unsaid_number({"arguments": {"brightness": 40}}, schema, "Turn on the lamp.") == ""
    assert le.unsaid_number({"arguments": {"minutes": 5}}, TIMER, "") == ""  # no words to check against


@pytest.mark.asyncio
async def test_a_tool_call_ollama_couldnt_parse_is_tried_again() -> None:
    eng = le.LocalEngine.__new__(le.LocalEngine)
    eng._info, eng._family, eng.registry, eng.stats = {}, {}, None, {"recovered": 0}
    tries: list[int] = []

    async def stream(*_a: Any, **_k: Any) -> Any:
        tries.append(1)
        if len(tries) < 3:
            raise RuntimeError('local model answered 500: {"error":"llama-server returned invalid tool call '
                               'arguments for \\"lights_set\\": unexpected end of JSON input"}')
        return "", [{"id": "c1", "name": "lights_set", "arguments": '{"room": "bedroom"}'}], ""

    eng._stream = stream  # type: ignore[method-assign]
    tools = [{"type": "function", "function": {"name": "lights_set", "parameters": {"type": "object"}}}]
    said, calls = await eng.reply([], tools, "m", voice=False)
    assert len(tries) == 3 and calls[0]["arguments"] == {"room": "bedroom"}


@pytest.mark.parametrize("heard, meant", [
    ("Set a timer for for minutes.", "Set a timer for four minutes."),
    ("Set a timer for ate minutes.", "Set a timer for eight minutes."),
    ("Turn the heat up to seventy too.", "Turn the heat up to seventy two."),
    ("Add flower to the shopping list.", "Add flour to the shopping list."),
    ("Play the whether station.", "Play the weather station."),
    ("Turn off the hall way light.", "Turn off the hallway light."),
    ("Dim the bed room light.", "Dim the bedroom light."),
    # left as heard
    ("I went to the store for twenty for the kids.", "I went to the store for twenty for the kids."),
    ("Set it to seventy to the right.", "Set it to seventy to the right."),
    ("Remind me to call time.", "Remind me to call time."),
    ("A flower for the table.", "A flower for the table."),
    ("I ate already.", "I ate already."),
    ("Two of them too.", "Two of them too."),
    ("Add the serial number to the list.", "Add the serial number to the list."),
    ("We need it at twenty to ten.", "We need it at twenty to ten."),
    ("Set it for two minutes too.", "Set it for two minutes too."),
    ("I ate at eight.", "I ate at eight."),
])
def test_homophones_in_a_request_are_put_right(heard: str, meant: str) -> None:
    from basil.voice.othervoice import fix_sounds

    assert fix_sounds(heard) == meant


def test_the_context_block_is_left_alone() -> None:
    from types import SimpleNamespace

    convo = SimpleNamespace(messages=[{"role": "user", "content": [
        {"type": "text", "text": "<context>\nhome: hall way\n</context>"},
        {"type": "text", "text": "Set a timer for for minutes."}]}])
    ctx = SimpleNamespace(user_text="Set a timer for for minutes.")
    le.heard_right(convo, ctx)
    assert [b["text"] for b in convo.messages[0]["content"]] == ["<context>\nhome: hall way\n</context>",
                                                                  "Set a timer for four minutes."]
    assert ctx.user_text == "Set a timer for four minutes."


HOME = {"lights": {"kitchen": "on", "hallway": "on", "bedroom": "off"}, "doors": {"front": "locked", "back": "unlocked"}}


@pytest.mark.parametrize("said, name, args, asks", [
    ("Text her that I'm on my way.", "message_draft", {"to": "her", "body": "on my way"}, True),
    ("Text her that I'm on my way.", "message_draft", {"to": "Sarah", "body": "on my way"}, True),
    ("Remind me about it.", "reminder_create", {"text": "it", "when": "tomorrow 9am"}, True),
    ("Add dinner with Sam to my calendar.", "calendar_create", {"title": "dinner", "when": "7pm"}, True),
    ("Turn off the light.", "lights_set", {"room": "kitchen", "on": False}, True),
    # said plainly, or the home settles it
    ("Text Mom that I'm on my way.", "message_draft", {"to": "Mom", "body": "x"}, False),
    ("Text my sister I'm late.", "message_draft", {"to": "sister", "body": "x"}, False),
    ("Text Mom I'm late.", "message_draft", {"to": "+15550100", "body": "x"}, False),
    ("Remind me to call the dentist tomorrow.", "reminder_create", {"text": "x", "when": "tomorrow"}, False),
    ("Remind me when I get home.", "reminder_create", {"text": "x", "when": "home"}, False),
    ("Turn on the light.", "lights_set", {"room": "bedroom", "on": True}, False),
    ("Turn off the kitchen light.", "lights_set", {"room": "kitchen", "on": False}, False),
    ("Turn off all the lights.", "lights_set", {"room": "kitchen", "on": False}, False),
    ("Lock the door.", "locks_set", {"door": "back", "locked": True}, False),
    ("Add milk to the list.", "list_add", {"list": "shopping", "item": "milk"}, False),
    ("Play some jazz.", "media_play", {"query": "jazz"}, False),
])
def test_who_when_or_which_nobody_said_is_asked_for(said: str, name: str, args: dict, asks: bool) -> None:
    ask = le.unclear_target({"name": name, "arguments": args}, said, HOME)
    assert bool(ask) is asks and (not ask or ask.endswith("?"))


def test_which_light_names_the_ones_it_could_be() -> None:
    ask = le.unclear_target({"name": "lights_set", "arguments": {"room": "kitchen", "on": False}}, "Turn it off.", HOME)
    assert ask == "Which light: the kitchen or the hallway?"


def test_the_home_is_read_from_the_newest_context_block() -> None:
    class C:
        messages = [{"role": "user", "content": [
            {"type": "text", "text": "<context>\nsource: voice\nhome: " + __import__("json").dumps(HOME) + "\n</context>"},
            {"type": "text", "text": "Turn off the light."}]},
            {"role": "assistant", "content": [{"type": "tool_use", "id": "1", "name": "lights_set", "input": {}}]}]
    assert le.home_of(C()) == HOME
    C.messages = [{"role": "user", "content": "Turn off the light."}]
    assert le.home_of(C()) == {}


@pytest.mark.asyncio
async def test_a_turn_that_would_guess_asks_and_runs_nothing() -> None:
    from basil.brain.engine import Conversation
    from basil.events import EventBus
    from basil.skills.registry import Tool, ToolContext, ToolRegistry

    ran: list[dict] = []

    async def done(args: dict, _ctx: Any) -> str:
        ran.append(args)
        return "done"

    reg = ToolRegistry()
    reg.register(Tool("message_draft", "Draft a text message.", {"type": "object", "properties": {
        "to": {"type": "string"}, "body": {"type": "string"}}, "required": ["to", "body"]}, done, category="system"))
    eng = le.LocalEngine(EventBus(), reg, "http://127.0.0.1:9/v1", "m", system_fn=lambda: "")

    async def reply(*_a: Any, **_k: Any) -> Any:
        return "", [{"id": "c1", "name": "message_draft", "arguments": {"to": "her", "body": "on my way"}}]

    eng.reply = reply  # type: ignore[method-assign]
    msgs = [{"role": "user", "content": [{"type": "text", "text": "Text her that I'm on my way."}]}]
    out = await eng.turn(Conversation("s", messages=msgs),
                         ToolContext(session="s", source="voice", user_text="Text her that I'm on my way."))
    assert not ran and "?" in out["text"] and not out.get("tool_calls")


def _c(name: str, **args: Any) -> dict:
    return {"id": name, "name": name, "arguments": args}


@pytest.mark.parametrize("said, calls, kept", [
    ("Turn off the kitchen light.", [_c("lights_set", room="kitchen", on=False), _c("media_play", query="x")], 1),
    ("Turn off the kitchen light.", [_c("lights_set", room="kitchen", on=False)] * 2, 1),
    ("Turn off the kitchen light.", [_c("get_state"), _c("lights_set", room="kitchen", on=False)], 2),
    ("Turn off the lights.", [_c("lights_set", room="kitchen", on=False), _c("lights_set", room="hall", on=False)], 2),
    ("Turn off the light and lock the door.", [_c("lights_set", room="kitchen"), _c("locks_set", door="front")], 2),
    ("Add milk to the list, then play some jazz.", [_c("list_add", item="milk"), _c("media_play", query="jazz")], 2),
])
def test_a_request_runs_only_the_calls_it_named(said: str, calls: list, kept: int) -> None:
    assert len(le.trim_calls(calls, said, [])) == kept


def test_a_later_round_doesnt_redo_what_ran_but_may_retry_a_failure() -> None:
    ran: list = []
    first = [_c("lights_set", room="kitchen", on=False)]
    assert le.trim_calls(first, "Turn off the kitchen light.", ran) == first
    assert le.trim_calls(first, "Turn off the kitchen light.", ran) == []  # the same call again
    assert le.trim_calls([_c("lights_set", room="hall", on=False)], "Turn off the kitchen light.", ran) == []
    ran.clear()  # the turn takes a failed call off ``ran``
    assert le.trim_calls(first, "Turn off the kitchen light.", ran) == first


def test_a_contact_from_the_context_or_a_short_name_is_not_asked_about() -> None:
    call = {"name": "message_draft", "arguments": {"to": "Dana", "body": "rent is in"}}
    assert le.unclear_target(call, "Text my landlord the rent is in.", {}, known='contacts: landlord Dana') == ""
    assert le.unclear_target({"name": "message_draft", "arguments": {"to": "Jo", "body": "x"}}, "Text Jo hi.", {}) == ""


def test_a_tool_name_spelled_another_way_is_the_registrys() -> None:
    names = ["list.add", "media.play", "calendar.lookup"]
    assert le.known_name("list_add", names) == "list.add"
    assert le.known_name("Media-Play", names) == "media.play"
    assert le.known_name("calendar.lookup", names) == "calendar.lookup"
    assert le.known_name("weather_get", names) == "weather_get"


LIST = {"type": "object", "properties": {"list": {"type": "string"}, "item": {"type": "string"}}, "required": ["item"]}
PLAY = {"type": "object", "properties": {"query": {"type": "string"}, "provider": {"type": "string"}}, "required": ["query"]}


@pytest.mark.parametrize("args, schema, said, want", [
    ({"list": "shopping", "item": "eggs"}, LIST, "Add eggs to the grocery list.", {"list": "grocery", "item": "eggs"}),
    ({"list": "shopping", "item": "eggs"}, LIST, "Add eggs to my shopping list.", {"list": "shopping", "item": "eggs"}),
    ({"list": "shopping", "item": "eggs"}, LIST, "Add eggs.", {"list": "shopping", "item": "eggs"}),
    ({"query": "jazz", "room": "kitchen"}, {"type": "object", "properties": {"query": {"type": "string"},
     "room": {"type": "string"}}, "required": ["query"]}, "Play jazz.", {"query": "jazz", "room": "kitchen"}),
    ({"query": "jazz", "provider": "Spotify"}, PLAY, "Play some jazz.", {"query": "jazz"}),
    ({"query": "jazz", "provider": "Spotify"}, PLAY, "Play jazz on Spotify.", {"query": "jazz", "provider": "Spotify"}),
])
def test_arguments_are_held_to_the_words(args: dict, schema: dict, said: str, want: dict) -> None:
    assert le.as_said(args, schema, said) == want


@pytest.mark.parametrize("said", [
    "Turn off the kitchen light. Play some jazz.",
    "Turn off the kitchen light, also play some jazz.",
    "Turn off the kitchen light plus some jazz.",
    "Turn off the kitchen light and some jazz.",
    "Play some jazz too, after the kitchen light.",
    "Turn off the kitchen light, and after that play some jazz.",
    "Kitchen light off as well as some jazz.",
])
def test_two_actions_however_joined_both_run(said: str) -> None:
    calls = [_c("lights_set", room="kitchen", on=False), _c("media_play", query="jazz")]
    assert len(le.trim_calls(calls, said, [])) == 2


@pytest.mark.parametrize(("said", "kept"), [
    ("remind me to call the dentist next week at 10 am", ""), ("remind me tomorrow at 9 am to pay rent", ""),
    ("remind me every week to call the dentist, starting next week at 10 am", "weekly"),
    ("remind me on mondays at 10 am from next week to call the dentist", "weekly"),
    ("remind me weekly to call the dentist, next week first", "weekly"), ("next week at 10 am", "weekly")])
def test_a_reminder_for_one_day_does_not_become_a_weekly_one(said: str, kept: str) -> None:
    """tactwell-fast set "call the dentist next week at 10 am" for every week."""
    [call] = le.trim_calls([_c("set_reminder", text="call the dentist", when="next week at 10 am", repeat="weekly")], said, [])
    assert call["arguments"].get("repeat", "") == kept


@pytest.mark.parametrize(("said", "asks"), [
    ("remind me to call the dentist next week at 10 am", "Which day next week?"),
    ("remind me next week to call the dentist", "Which day next week?"),
    ("Remind me to call Mom this weekend.", "Which day this weekend?"),
    ("remind me to pay rent next month at 9 am", "Which day next month?"),
    ("remind me tomorrow at 9 am to book next week's trip", ""), ("remind me in 10 minutes to plan next week", ""),
    ("remind me on tuesday to plan next week", ""), ("remind me tuesday next week at 10 am to call the dentist", ""),
    ("remind me every monday at 9 am to plan next week", ""), ("next week at 10 am", ""), ("remind me at 5 pm to call Mom", "")])
def test_next_week_is_asked_about_not_set_for_today(said: str, asks: str) -> None:
    """tactwell-fast passed on "at 10 am" alone, and the reminder was set for today."""
    assert le.unclear_day(_c("set_reminder", text="x", when="at 10 am"), said) == asks
