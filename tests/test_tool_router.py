"""The tool router (Dec 8, JARVIS research round 1): a local turn is offered the 5 to 10 tools that fit what was
asked, chosen only from the tools the turn may use, so the offline and compact-tier rules still hold."""
from __future__ import annotations

from typing import Any

import pytest

from basil.brain import router
from basil.brain.engine import Conversation
from basil.brain.local_engine import CLOUD_TOOLS, CORE_TOOLS, FAST_TOOLS, LocalEngine, tools_for
from basil.events import EventBus
from basil.skills.registry import ToolContext
from tests.test_local_engine import FakeModelServer, tool_call, words

MODEL = "gpt-oss:20b"


@pytest.fixture(autouse=True)
def _fixed_toolbelt(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The router is what a local turn uses with tool pruning off (brain/prune.py, tests/test_tool_pruning.py)."""
    monkeypatch.setenv("BASIL_TOOL_PRUNING", "0")

# (what the user says, a tool that must be offered for it)
ASKS = [
    ("turn on the kitchen lights", "set_light"),
    ("dim the living room lamp to 30 percent", "set_light"),
    ("is the garage open", "get_house_state"),
    ("did I lock the back door", "get_house_state"),
    ("goodnight, night mode", "set_house_mode"),
    ("set a timer for 10 minutes", "set_timer"),
    ("remind me at 6 to call the plumber", "set_reminder"),
    ("what reminders do I have", "list_reminders"),
    ("cancel my 7 am alarm", "cancel_reminder"),
    ("add buy milk to my tasks", "add_task"),
    ("what's on my to do list", "list_tasks"),
    ("remember that the wifi password is on the fridge", "remember"),
    ("what did I decide about the paint colour", "search_conversations"),
    ("jot a note: call the bank", "write_note"),
    ("focus for an hour", "focus"),
    ("what's on my calendar tomorrow", "calendar_events"),
    ("any conflicts this week", "conflict_radar"),
    ("will it rain today", "local_weather"),
    ("any new email", "email_summary"),
    ("who hasn't gotten back to me", "awaiting_replies"),
    ("when is my package arriving", "packages"),
    ("how did I sleep", "health_summary"),
    ("should I lift heavy today", "training_today"),
    ("I meditated", "habit_log"),
    ("what's due this week for class", "coursework_due"),
    ("when is mom's birthday", "person_get"),
    ("what do I owe people", "list_open_loops"),
    ("what did I miss", "what_did_i_miss"),
    ("how's my day looking", "how_is_my_day"),
    ("anything I should know", "heads_up"),
    ("have my staff look into flights", "assign_task"),
    ("show me the scorecard", "kpi_scorecard"),
]


@pytest.fixture
def belt(settings, fake_client):  # type: ignore[no-untyped-def]
    """The real toolbelt: CORE_TOOLS as the app registers them, with their real descriptions."""
    from basil.app import BasilApp

    app = BasilApp(settings, client=fake_client, background=False)
    try:
        tools = tools_for(app.brain.registry, CORE_TOOLS)
        tools += [{"type": "function", "function": {"name": "local_weather", "description": "Today's weather and "
                   "forecast where the user is: temperature, rain, snow.", "parameters": {}}}] \
            if not any(t["function"]["name"] == "local_weather" for t in tools) else []
        yield tools
    finally:
        app.db.close()


def _names(tools: list[dict[str, Any]]) -> list[str]:
    return [t["function"]["name"] for t in tools]


@pytest.mark.parametrize("said,tool", ASKS)
def test_the_right_tool_is_in_a_short_list(belt, said: str, tool: str) -> None:  # type: ignore[no-untyped-def]
    picked = router.route(belt, said)
    assert router.ROUTE_MIN <= len(picked) <= router.ROUTE_MAX
    assert tool in _names(picked), f"{said!r} -> {_names(picked)}"


def test_nothing_matched_still_gets_the_everyday_tools(belt) -> None:  # type: ignore[no-untyped-def]
    picked = _names(router.route(belt, "hmm"))
    assert len(picked) == router.ROUTE_MIN and {"get_house_state", "set_light"} <= set(picked)


def test_a_follow_up_keeps_the_tool_just_used(belt) -> None:  # type: ignore[no-untyped-def]
    convo = [{"role": "user", "content": "kitchen light on"},
             {"role": "assistant", "content": [{"type": "tool_use", "id": "1", "name": "set_light", "input": {}}]},
             {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "1", "content": "ok"}]}]
    assert router.recent_tools(convo) == ["set_light"]
    assert "set_light" in _names(router.route(belt, "and make it warmer", router.recent_tools(convo)))


def test_it_only_ever_chooses_from_what_it_was_given(belt) -> None:  # type: ignore[no-untyped-def]
    offline = [t for t in belt if t["function"]["name"] not in CLOUD_TOOLS]
    for said, _ in ASKS:
        assert set(_names(router.route(offline, said))) <= set(_names(offline))
    short = belt[:7]
    assert router.route(short, "any new email") == short  # already short: as it is


# ---------------------------------------------------------------------------------------------- in the local turn
def _registry(ran: list[str]) -> Any:
    from basil.skills.registry import Tool, ToolRegistry, obj_schema

    reg = ToolRegistry()

    def handler(name: str) -> Any:
        async def run(a: dict[str, Any], c: Any) -> Any:
            ran.append(name)
            return {"ok": True}
        return run

    for name in set(CORE_TOOLS) | CLOUD_TOOLS:
        reg.register(Tool(name, f"{name.replace('_', ' ')}.", obj_schema({"room": {"type": "string"}}),
                          handler(name)))
    return reg


async def _turn(text: str, replies: list[Any], offline: bool = False, tier: str = "full"):  # type: ignore[no-untyped-def]
    ran: list[str] = []
    convo = Conversation("voice:kitchen", messages=[{"role": "user", "content": [{"type": "text", "text": text}]}])
    async with FakeModelServer(replies) as fake:
        eng = LocalEngine(EventBus(), _registry(ran), fake.url, MODEL, lambda: "You are Basil.")
        eng.offline_fn = lambda: offline
        eng._tiers[MODEL] = tier
        out = await eng.turn(convo, ToolContext(session="voice:kitchen", source="voice", user_text=text), voice=True)
    return out, ran, [{t["function"]["name"] for t in r.get("tools") or []} for r in fake.requests]


async def test_a_local_turn_is_offered_5_to_10_tools(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_TOOL_ROUTER", raising=False)
    out, ran, offered = await _turn("turn on the kitchen light", [tool_call("set_light", {"room": "kitchen"}),
                                                                  words("Kitchen's on.")])
    assert ran == ["set_light"] and all(router.ROUTE_MIN <= len(o) <= router.ROUTE_MAX for o in offered)
    assert "set_light" in offered[0] and offered[0] == offered[1]  # the same list for every round of the turn


async def test_a_tool_the_router_left_out_but_the_turn_allows_still_runs(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_TOOL_ROUTER", raising=False)
    out, ran, offered = await _turn("turn on the kitchen light", [tool_call("habit_log", {}), words("Logged.")])
    assert "habit_log" not in offered[0]
    assert ran == ["habit_log"] and out["tool_calls"][0]["ok"] is True  # routing trims the prompt; it isn't a gate


async def test_offline_the_router_never_brings_back_a_cloud_tool(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_TOOL_ROUTER", raising=False)
    out, ran, offered = await _turn("any new email", [tool_call("email_summary", {}), words("Nothing new.")],
                                    offline=True)
    assert not offered[0] & CLOUD_TOOLS and ran == [] and out["tool_calls"][0]["ok"] is False


async def test_the_compact_tier_routes_within_its_own_tools(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("BASIL_TOOL_ROUTER", raising=False)
    out, ran, offered = await _turn("set a timer for 5 minutes", [tool_call("habit_log", {}), words("Done.")],
                                    tier="compact")
    assert offered[0] <= set(FAST_TOOLS) and len(offered[0]) <= router.ROUTE_MAX and "set_timer" in offered[0]
    assert ran == [] and out["tool_calls"][0]["ok"] is False  # not a compact-tier tool: refused as before


async def test_turned_off_every_allowed_tool_is_offered(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("BASIL_TOOL_ROUTER", "0")
    _, _, offered = await _turn("turn on the kitchen light", [words("Okay.")])
    assert offered[0] == set(CORE_TOOLS)
