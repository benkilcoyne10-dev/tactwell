"""Tool pruning for the local mind (Dec 14, brain/prune.py): every registered tool is in reach of a local model,
and a turn's prompt carries the few that fit what was asked, terse, plus a core set and ``search_tools``."""
from __future__ import annotations

import json
from typing import Any

import pytest

from basil.brain import prune
from basil.brain.engine import Conversation
from basil.brain.local_engine import ASKS_FIRST, COMPACT_CTX, MAX_TOKENS, LocalEngine, approx_tokens, tools_for
from basil.events import EventBus
from basil.skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from tests.test_fast_local import Ollama
from tests.test_local_engine import FakeModelServer, tool_call, words
from tests.tool_pruning_prompts import HELD_OUT, HELD_OUT_2, PROMPTS

MODEL = "gpt-oss:20b"
# the core set and search_tools ride on every shortlist; a local turn is never offered a confirm (ASKS_FIRST)
OFFERED_CORE = [n for n in prune.CORE if n not in ASKS_FIRST]
FIXED = len(OFFERED_CORE) + 1


@pytest.fixture
def app(settings, fake_client):  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    basil = BasilApp(settings, client=fake_client, background=False)
    try:
        yield basil
    finally:
        basil.db.close()


@pytest.fixture
def catalog(app) -> list[dict[str, Any]]:  # type: ignore[no-untyped-def]
    """The real toolbelt, as a local turn reads it: every tool the app registers, with its real schema."""
    return tools_for(app.brain.registry, tuple(app.brain.registry.names()))


def _names(tools: list[dict[str, Any]]) -> list[str]:
    return [t["function"]["name"] for t in tools]


def _misses(catalog: list[dict[str, Any]], prompts: list[Any]) -> list[tuple[str, list[str]]]:
    out = []
    for _, said, want in prompts:
        names = _names(prune.shortlist(catalog, said))
        if (set(want) if not isinstance(want, str) else {want}) <= ASKS_FIRST:  # never offered to a local turn
            assert not set(names) & ASKS_FIRST, (said, names)
            continue
        if not {want} & set(names) if isinstance(want, str) else not set(want) & set(names):
            out.append((said, names))
    return out


# ---------------------------------------------------------------------------------------------- recall and size
def test_the_right_tool_is_on_the_shortlist_nine_times_in_ten(catalog) -> None:  # type: ignore[no-untyped-def]
    assert len(catalog) > 200 and len(PROMPTS) >= 30
    assert {area for area, _, _ in PROMPTS} == {"home", "mail", "calendar", "tasks", "documents", "fitness"}
    misses = _misses(catalog, PROMPTS)
    assert 1 - len(misses) / len(PROMPTS) >= 0.9, misses


@pytest.mark.parametrize("prompts", [HELD_OUT, HELD_OUT_2], ids=["held_out", "held_out_2"])
def test_wording_it_was_not_tuned_on_still_mostly_lands(catalog, prompts) -> None:  # type: ignore[no-untyped-def]
    # measured Dec 14: 23 of 24 and 24 of 28. A floor, so a change that hurts unseen wording shows
    misses = _misses(catalog, prompts)
    assert 1 - len(misses) / len(prompts) >= 0.8, misses


def test_a_turns_schemas_stay_under_the_budget(catalog) -> None:  # type: ignore[no-untyped-def]
    assert approx_tokens(catalog) > 30000  # what one turn would carry without pruning
    for _, said, _ in PROMPTS + HELD_OUT + HELD_OUT_2:
        picked = prune.shortlist(catalog, said)
        assert approx_tokens(picked) <= prune.TOKEN_BUDGET, said  # the repo's own (cautious) count
        assert len(json.dumps(picked)) / 4 <= prune.TOKEN_BUDGET, said
        assert prune.PICKS + 4 <= len(picked) - FIXED <= prune.SHORTLIST_MAX, (said, _names(picked))


# ---------------------------------------------------------------------------------------------- the core set
def test_the_core_set_and_the_search_ride_on_every_turn(catalog) -> None:  # type: ignore[no-untyped-def]
    for said in ("turn off the kitchen lights", "bench 185 for 5", "hmm", ""):
        names = _names(prune.shortlist(catalog, said))
        assert names[-FIXED:] == [*OFFERED_CORE, prune.SEARCH], said
        assert len(names) == len(set(names))


def test_an_everyday_request_that_names_no_tool_still_gets_one(catalog) -> None:  # type: ignore[no-untyped-def]
    # none of these shares a word with the tool it needs
    for said, want in (("it's gloomy in here", "set_light"), ("I'm shivering", "set_thermostat"),
                       ("put on something mellow", "spotify"), ("poke me about it at four", "set_reminder"),
                       ("hmm", "calendar_events")):
        assert want in _names(prune.shortlist(catalog, said)), said
    # and what leads the list is the same from turn to turn, for the model server's prompt cache
    first = [_names(prune.shortlist(catalog, said))[:5] for said in ("hmm", "bench 185 for 5", "any new email")]
    assert first == [list(prune.EVERYDAY[:5])] * 3


def test_a_toolbelt_that_fits_the_budget_is_offered_whole() -> None:
    belt = [{"type": "function", "function": {"name": f"tool_{i}", "description": "Does a thing.",
                                              "parameters": {"type": "object", "properties": {}}}}
            for i in range(prune.SHORTLIST_MAX)]
    assert _names(prune.shortlist(belt, "nothing here matches")) == [*_names(belt), prune.SEARCH]


def test_it_only_chooses_from_the_active_tools(catalog) -> None:  # type: ignore[no-untyped-def]
    fitness = [t for t in catalog if t["function"]["name"].startswith(("log_", "lift_", "habit_", "health_"))]
    assert len(fitness) > prune.PICKS
    for _, said, _ in PROMPTS:
        names = set(_names(prune.shortlist(fitness, said)))
        assert names <= set(_names(fitness)) | {prune.SEARCH}, said  # no core tool, no lights: they aren't active
    few = fitness[:5]
    assert _names(prune.shortlist(few, "anything")) == [*_names(few), prune.SEARCH]  # already short: offered whole


def test_a_tool_used_a_moment_ago_stays_on_offer(catalog) -> None:  # type: ignore[no-untyped-def]
    assert "pain_log" not in _names(prune.shortlist(catalog, "and make it a five"))
    assert "pain_log" in _names(prune.shortlist(catalog, "and make it a five", recent=["pain_log"]))


# ---------------------------------------------------------------------------------------------- terse schemas
def test_terse_never_changes_a_name_a_type_or_what_is_required(catalog) -> None:  # type: ignore[no-untyped-def]
    def shape(schema: Any) -> Any:
        if not isinstance(schema, dict):
            return schema
        return {"type": schema.get("type"), "enum": schema.get("enum"), "required": schema.get("required") or [],
                "items": shape(schema.get("items")),
                "properties": {k: shape(v) for k, v in (schema.get("properties") or {}).items()}}

    for tool in catalog:
        fn = tool["function"]
        for tight in (False, True):
            short = prune.terse(tool, tight=tight)["function"]
            assert short["name"] == fn["name"]
            assert shape(short["parameters"]) == shape(fn["parameters"]), fn["name"]
            assert short["description"] and len(short["description"]) <= max(len(fn["description"]),
                                                                              prune.DESC_CHARS), fn["name"]
    assert approx_tokens([prune.terse(t) for t in catalog]) < 0.75 * approx_tokens(catalog)


def test_terse_keeps_whole_sentences_and_drops_the_rest() -> None:
    tool = {"type": "function", "function": {
        "name": "set_reminder", "description": "Set a reminder. " + "It can repeat on many kinds of days. " * 8,
        "parameters": {"type": "object", "additionalProperties": False, "required": ["text"], "properties": {
            "text": {"type": "string", "description": "what to say " * 20, "default": "x"},
            "repeat": {"type": "string", "enum": ["daily", "weekly"], "description": "how often"}}}}}
    fn = prune.terse(tool)["function"]
    assert fn["description"].startswith("Set a reminder.") and fn["description"].endswith(".")
    assert len(fn["description"]) <= prune.DESC_CHARS
    assert fn["parameters"] == {"type": "object", "required": ["text"], "properties": {
        "text": {"type": "string", "description": fn["parameters"]["properties"]["text"]["description"]},
        "repeat": {"type": "string", "enum": ["daily", "weekly"]}}}
    assert len(fn["parameters"]["properties"]["text"]["description"]) <= prune.PARAM_CHARS + 1
    assert "description" not in prune.terse(tool, tight=True)["function"]["parameters"]["properties"]["text"]


# ---------------------------------------------------------------------------------------------- search_tools
def test_search_finds_tools_the_shortlist_left_out(catalog) -> None:  # type: ignore[no-untyped-def]
    shown = _names(prune.shortlist(catalog, "what's my deadlift PR"))
    found = prune.search(catalog, "porch camera", exclude=shown)
    assert "camera_events" in _names(found) and 0 < len(found) <= prune.SEARCH_K
    assert not set(_names(found)) & set(shown)  # never one already on offer
    assert all(len(t["function"]["description"]) <= prune.DESC_CHARS + 1 for t in found)  # terse too
    assert prune.search(catalog, "zzzz qqqq") == []
    told = json.loads(prune.found_message(found))
    assert [f["name"] for f in told["found"]] == _names(found) and "call" in told["note"].lower()
    assert json.loads(prune.found_message([]))["found"] == []


def test_after_a_search_the_turn_still_fits_the_budget(catalog) -> None:  # type: ignore[no-untyped-def]
    first = prune.shortlist(catalog, "what's my deadlift PR")
    found = prune.search(catalog, "thermostat temperature", exclude=_names(first))
    after = prune.with_found(first, found)
    names = _names(after)
    assert names[:len(found)] == _names(found) and names[-FIXED:] == [*OFFERED_CORE, prune.SEARCH]
    assert approx_tokens(after) <= prune.TOKEN_BUDGET and len(names) == len(set(names))


# ---------------------------------------------------------------------------------------------- in the local turn
class Packs(ToolRegistry):
    """A registry that knows which tools are on right now (the chosen packs), as ``ToolRegistry.active`` will."""

    on: Any = None  # names, or None for every tool

    def active(self) -> list[Tool]:
        return [t for t in self.list() if self.on is None or t.name in self.on]


def _registry(ran: list[tuple[str, dict[str, Any]]]) -> Packs:
    reg = Packs()

    def handler(name: str) -> Any:
        async def run(a: dict[str, Any], c: Any) -> Any:
            ran.append((name, a))
            return {"ok": True}
        return run

    tools = {"set_thermostat": "Set the thermostat target temperature in degrees.",
             "set_light": "Turn a room's light on or off.", "get_house_state": "Lights, locks and the thermostat.",
             "set_blinds": "Raise or lower the window blinds.",
             "confirm_action": "Confirm a pending unlock.", "cancel_action": "Cancel a pending unlock.",
             "remember": "Save something the user told you.", "recall": "Search saved memories."}
    tools.update({f"report_{i}": f"The weekly sales report for region {i}, with totals." for i in range(20)})
    for name, description in tools.items():
        reg.register(Tool(name, description, obj_schema({"room": {"type": "string"}, "target_f": {"type": "number"}}),
                          handler(name)))
    return reg


async def _turn(said: str, replies: list[Any], setup: Any = None,
                offline: bool = False) -> tuple[dict[str, Any], list[Any], list[list[str]]]:
    ran: list[Any] = []
    async with FakeModelServer(replies, MODEL) as fake:
        eng = LocalEngine(EventBus(), _registry(ran), fake.url, MODEL, lambda: "You are Basil.")
        eng.offline_fn = lambda: offline
        if setup is not None:
            setup(eng)
        convo = Conversation("zz-test", messages=[{"role": "user", "content": [{"type": "text", "text": said}]}])
        out = await eng.turn(convo, ToolContext(session="zz-test", source="chat", user_text=said))
    return out, ran, [_names(r.get("tools") or []) for r in fake.requests]


async def test_a_local_turn_sends_the_shortlist_not_the_toolbelt(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_TOOL_PRUNING", raising=False)
    out, ran, sent = await _turn("turn on the kitchen light", [tool_call("set_light", {"room": "kitchen"}),
                                                              words("On.")])
    # of the registry's 28 tools: the everyday ones, the core set, the search, and no report
    assert sent[0] == ["set_light", "set_thermostat", "get_house_state", *OFFERED_CORE, prune.SEARCH]
    assert ran == [("set_light", {"room": "kitchen"})] and out["text"] == "On."


async def test_search_tools_brings_a_tool_in_for_the_next_step(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_TOOL_PRUNING", raising=False)
    out, ran, sent = await _turn("the weekly sales report for region 3", [
        tool_call("search_tools", {"query": "window blinds"}),
        tool_call("set_blinds", {"room": "den"}, cid="call_2"), words("Done.")])
    assert "set_blinds" not in sent[0] and prune.SEARCH in sent[0]
    assert sent[1][0] == "set_blinds" and sent[1][-FIXED:] == [*OFFERED_CORE, prune.SEARCH]  # the same turn
    assert ran == [("set_blinds", {"room": "den"})]  # the search itself runs no tool
    search, call = out["tool_calls"]
    assert search["name"] == prune.SEARCH and search["ok"] is True
    assert "set_blinds" in [f["name"] for f in json.loads(search["result"])["found"]]
    assert call["name"] == "set_blinds" and call["ok"] is True and out["text"] == "Done."


async def test_the_shortlist_trims_the_prompt_and_is_not_a_gate(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_TOOL_PRUNING", raising=False)
    out, ran, sent = await _turn("the weekly sales report for region 3", [
        tool_call("set_blinds", {"room": "den"}), tool_call("launch_rocket", {}, cid="call_2"), words("Hm.")])
    assert "set_blinds" not in sent[0] and ran == [("set_blinds", {"room": "den"})]  # registered: it runs
    refused = out["tool_calls"][1]  # not a tool at all: never run, and the model is pointed at the search
    assert refused["name"] == "launch_rocket" and refused["ok"] is False and "search_tools" in refused["result"]


async def test_the_active_tools_are_the_only_ones_in_reach(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_TOOL_PRUNING", raising=False)
    active = ["set_light", "get_house_state", "remember"]  # what a pack would leave on

    def only_these(eng: LocalEngine) -> None:
        eng.registry.on = active

    out, ran, sent = await _turn("set the thermostat to 68", [
        tool_call("set_thermostat", {"target_f": 68}),
        tool_call("search_tools", {"query": "thermostat"}, cid="call_2"), words("I can't do that here.")],
        setup=only_these)
    assert set(sent[0]) == {*active, prune.SEARCH} and ran == []
    assert out["tool_calls"][0]["ok"] is False  # registered but not active: not run
    assert json.loads(out["tool_calls"][1]["result"])["found"] == []  # and the search can't bring it back


async def test_a_broken_active_list_falls_back_to_every_tool(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_TOOL_PRUNING", raising=False)

    def broken(eng: LocalEngine) -> None:
        eng.registry.on = 5  # not a list of names: active() raises

    _, ran, sent = await _turn("turn on the kitchen light", [words("Ok.")], setup=broken)
    assert "set_light" in sent[0]


# ---------------------------------------------------------------------------------------------- the off switch
async def test_turned_off_the_local_turn_is_as_it_was(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("BASIL_TOOL_PRUNING", "0")
    assert prune.enabled() is False
    out, ran, sent = await _turn("the weekly sales report for region 3", [
        tool_call("search_tools", {"query": "report"}), words("Hm.")])
    # the fixed toolbelt (CORE_TOOLS), full schemas, no search, and nothing outside it runs
    assert set(sent[0]) == {"set_light", "get_house_state", "remember", "recall"}
    assert ran == [] and out["tool_calls"][0]["ok"] is False and "Use only the tools" in out["tool_calls"][0]["result"]


async def test_offline_keeps_the_fixed_offline_toolbelt(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_TOOL_PRUNING", raising=False)
    _, _, sent = await _turn("turn on the kitchen light", [words("On.")], offline=True)
    assert set(sent[0]) == {"set_light", "get_house_state", "remember", "recall"}  # no search, no report tools


@pytest.mark.parametrize("value, on", [("0", False), ("off", False), ("false", False), ("no", False),
                                       ("1", True), ("", True)])
def test_the_one_setting(monkeypatch, value: str, on: bool) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("BASIL_TOOL_PRUNING", value)
    assert prune.enabled() is on


def test_claudes_turns_keep_the_full_schemas(app, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_TOOL_PRUNING", raising=False)
    sent = {t["name"]: t for t in app.brain.tools_payload() if "input_schema" in t}
    # every tool's full schema still goes (the dormant ones deferred, brain/tool_tiers.py), plus Claude's search_tools
    assert prune.SEARCH in sent and app.brain.registry.get(prune.SEARCH) is None
    assert len(sent) == len(app.brain.registry.names()) + 1 > 200
    for tool in app.brain.registry.list():
        assert sent[tool.name]["description"] == tool.description
        assert sent[tool.name]["input_schema"] == tool.input_schema


# ---------------------------------------------------------------------------------------------- the small model
async def test_the_4k_model_gets_the_whole_toolbelt_in_reach_and_still_fits(bus, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_TOOL_PRUNING", raising=False)
    ran: list[Any] = []
    said = "set the thermostat to 68"  # not one of the compact tier's fixed tools
    async with Ollama([tool_call("set_thermostat", {"target_f": 68}), words("Set.")], "tactwell-fast", "qwen3",
                      COMPACT_CTX) as fake:
        eng = LocalEngine(bus, _registry(ran), fake.url, "tactwell-fast", lambda: "You are Basil. " + "Persona. " * 2000)
        history = [{"role": r, "content": [{"type": "text", "text": f"turn {i} " + "words " * 60}]}
                   for i in range(30) for r in ("user", "assistant")]
        convo = Conversation("v", messages=[*history, {"role": "user", "content": [{"type": "text", "text": said}]}])
        await eng.turn(convo, ToolContext(session="v", source="voice", user_text=said), voice=True)
    sent = fake.requests[0]
    assert "set_thermostat" in _names(sent["tools"]) and ran == [("set_thermostat", {"target_f": 68})]
    used = sum(approx_tokens(m if i else m["content"]) for i, m in enumerate(sent["messages"]))
    assert approx_tokens(sent["tools"]) <= prune.TOKEN_BUDGET
    assert used + approx_tokens(sent["tools"]) + MAX_TOKENS <= COMPACT_CTX  # as the engine counts it
