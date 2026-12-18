"""The 0.2.0 pieces together: the pack pick (#83) decides the local shortlist (#84), a local turn sends that
shortlist to Ollama's own API with the context floor (#85), and a pack switches its core feature on (#86)."""
from __future__ import annotations

from typing import Any

import pytest

from basil import packs
from basil.automations import enabled as house_rules_on
from basil.brain import local_engine, prune
from basil.brain.local_engine import LocalEngine, tools_for
from basil.cos.docsin import enabled as docs_in_on
from basil.events import EventBus
from basil.integrations.voicelog import enabled as training_log_on
from basil.skills.registry import Tool, ToolRegistry, obj_schema
from tests.test_local_default_path import QWEN_CAPS, Ollama, _convo, _ctx
from tests.test_local_engine import words

QWEN = "qwen3:4b-instruct-2507-q4_K_M"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(packs, "_switched", set())
    monkeypatch.setattr(packs, "_at_start", None)
    for pack in packs.PACKS.values():
        for flag in pack["flags"]:
            monkeypatch.delenv(flag, raising=False)
    for name in (packs.ENV, "BASIL_TOOL_PRUNING", local_engine.CTX_ENV):
        monkeypatch.delenv(name, raising=False)


def _names(tools: list[dict[str, Any]]) -> list[str]:
    return [(t.get("function") or {}).get("name") for t in tools]


def test_a_skipped_pack_never_reaches_the_shortlist(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp

    basil = BasilApp(settings, client=fake_client, background=False)
    try:
        eng = LocalEngine(EventBus(), basil.registry, "http://127.0.0.1:9", QWEN, lambda: "S")
        short = lambda said: _names(prune.shortlist(tools_for(basil.registry, eng.active_tools()), said))  # noqa: E731
        assert "set_light" in short("turn on the kitchen light")  # no pick saved: every tool, as on main
        assert "log_set" in short("log a set of squats, 5 reps at 185")

        packs.apply(basil, ["fitness"])
        assert "set_light" not in short("turn on the kitchen light")
        assert "set_light" not in _names(prune.search(tools_for(basil.registry, eng.active_tools()), "light"))
        assert "log_set" in short("log a set of squats, 5 reps at 185") and prune.SEARCH in short("hi")

        packs.apply(basil, ["home_voice"])
        assert "set_light" in short("turn on the kitchen light")
        assert "log_set" not in short("log a set of squats, 5 reps at 185")
    finally:
        basil.db.close()


def _registry() -> ToolRegistry:
    reg = ToolRegistry()

    async def run(a: dict[str, Any], c: Any) -> Any:
        return {"ok": True}

    packed = {"set_light": "house", "log_set": "gym"}  # the categories the real tools carry (packs.PACKS)
    tools = {"set_light": "Turn a room's light on or off.", "log_set": "Log a set: exercise, reps and weight.",
             "confirm_action": "Confirm a pending unlock.", "cancel_action": "Cancel a pending unlock.",
             "remember": "Save something the user told you.", "recall": "Search saved memories."}
    tools.update({f"report_{i}": f"The weekly sales report for region {i}, with totals." for i in range(20)})
    for name, description in tools.items():
        reg.register(Tool(name, description, obj_schema({"room": {"type": "string"}}), run,
                          category=packed.get(name, "general")))
    return reg


@pytest.mark.parametrize("picked, light", [(None, True), (["fitness"], False)])
async def test_a_local_turn_sends_the_context_floor_and_the_pruned_list(bus, picked, light) -> None:  # type: ignore[no-untyped-def]
    reg = _registry()
    reg.offer = packs.offer(picked)
    installed = {QWEN: {"family": "qwen3", "params": "4.0B", "caps": QWEN_CAPS}}
    async with Ollama([words("Done.")], QWEN, installed) as fake:
        eng = LocalEngine(bus, reg, fake.url, QWEN, lambda: "S")
        eng.hw = {"tier": 2}
        await eng.turn(_convo("turn on the kitchen light"), _ctx("turn on the kitchen light"), voice=True)
    turn = fake.requests[0]
    assert turn["options"]["num_ctx"] == local_engine.CTX_FLOOR and "max_tokens" not in turn  # #85: /api/chat
    sent = _names(turn["tools"])
    assert len(sent) < len(reg.names()) and sent[-1] == prune.SEARCH  # #84: a shortlist, not the toolbelt
    assert ("set_light" in sent) is light  # #83: a skipped pack's tool is not in it
    assert not any(n.startswith("report_") for n in sent)


def test_turning_a_pack_on_flips_its_core_setting() -> None:
    env: dict[str, str] = {}
    assert not (training_log_on(env) or docs_in_on(env) or house_rules_on(env))
    packs.apply_env(["fitness"], env)
    assert training_log_on(env) and not docs_in_on(env) and not house_rules_on(env)
    packs.apply_env(["life_admin"], env)
    assert docs_in_on(env) and not training_log_on(env)
    packs.apply_env(["home_voice"], env)
    assert house_rules_on(env) and not docs_in_on(env)
    packs.apply_env([], env)
    assert not (training_log_on(env) or docs_in_on(env) or house_rules_on(env))


def test_only_house_rules_ask_for_a_restart() -> None:
    env: dict[str, str] = {}
    packs.apply_env(None, env)  # start-up: no pick saved
    packs.apply_env(["home_voice", "life_admin", "fitness"], env)  # all three core switches flip on, live
    assert packs.needs_restart() == ["House rules"]
