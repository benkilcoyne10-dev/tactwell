"""Risk tests for 0.1.5's offline tool list and receipt replies (basil/brain/local_engine.py, brain/receipts.py),
on top of test_offline_receipts.py.

The promise: offline, or on the compact tier, the local mind only runs tools it was offered, and what Basil says
after an action comes from the calls, never from the model's guess. These pin the edges: every cloud tool, the
compact tier online, a name with a leaked channel marker, words and a call in the same reply, and what is said when
the only thing the model tried was refused.
"""
from __future__ import annotations

from typing import Any

import pytest

from basil.brain import local_engine
from basil.brain.engine import Conversation
from basil.brain.local_engine import CLOUD_TOOLS, CORE_TOOLS, FAST_TOOLS, LocalEngine
from basil.brain.receipts import NOT_OFFERED, RECEIPTS, receipt
from basil.events import EventBus
from basil.skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from tests.test_local_engine import FakeModelServer, tool_call, words

MODEL = "gpt-oss:20b"


def _registry(names: set[str], ran: list[str]) -> ToolRegistry:
    reg = ToolRegistry()

    def handler(name: str) -> Any:
        async def run(a: dict[str, Any], c: Any) -> Any:
            ran.append(name)
            return {"ok": True}
        return run

    schema = obj_schema({"room": {"type": "string"}, "on": {"type": "boolean"}})
    for name in names:
        reg.register(Tool(name, f"{name} tool.", schema, handler(name)))
    return reg


async def _run(replies: list[Any], offline: bool, tier: str = "full",
               names: set[str] | None = None) -> tuple[dict[str, Any], list[str], list[str], FakeModelServer]:
    bus, ran, heard = EventBus(), [], []
    bus.subscribe("brain.text", lambda e: heard.append(e.data["delta"]))
    convo = Conversation("voice:kitchen", messages=[{"role": "user", "content": [{"type": "text", "text": "hi"}]}])
    ctx = ToolContext(session="voice:kitchen", source="voice", user_text="hi")
    async with FakeModelServer(replies) as fake:
        eng = LocalEngine(bus, _registry(names or set(CORE_TOOLS) | CLOUD_TOOLS, ran), fake.url, MODEL,
                          lambda: "You are Basil.")
        eng.offline_fn = lambda: offline
        eng._tiers[MODEL] = tier  # what tier() would find for a 4k Qwen3 model
        out = await eng.turn(convo, ctx, voice=True)
    return out, ran, heard, fake


def _offered(fake: FakeModelServer) -> set[str]:
    return {t["function"]["name"] for t in fake.requests[0].get("tools") or []}


# ---------------------------------------------------------------------------------------------- never offered, never run
@pytest.mark.parametrize("name", sorted(CLOUD_TOOLS))
async def test_offline_no_cloud_tool_is_offered_or_runs(name: str) -> None:
    out, ran, _, fake = await _run([tool_call(name, {}), words("All done.")], offline=True)
    assert name not in _offered(fake)
    assert ran == [] and out["tool_calls"][0]["ok"] is False


@pytest.mark.parametrize("name", sorted(set(CORE_TOOLS) - set(FAST_TOOLS)))
async def test_the_compact_tier_runs_only_its_own_tools_even_online(name: str, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("BASIL_TOOL_PRUNING", "0")  # pruned, every active tool is in reach by design (brain/prune.py)
    out, ran, _, fake = await _run([tool_call(name, {}), words("Done.")], offline=False, tier="compact")
    assert _offered(fake) <= set(FAST_TOOLS) and name not in _offered(fake)
    assert ran == [] and out["tool_calls"][0]["ok"] is False


@pytest.mark.parametrize("raw", ["email_summary<|channel|>commentary", "email summary", "email_summary\n",
                                 "EMAIL_SUMMARY", "functions.email_summary"])
async def test_a_mangled_cloud_tool_name_is_still_refused_offline(raw: str) -> None:
    out, ran, _, _ = await _run([tool_call(raw, {}), words("You have no new email.")], offline=True)
    assert ran == [] and out["tool_calls"][0]["ok"] is False


async def test_a_leaked_marker_on_an_offered_tool_still_runs_it() -> None:
    out, ran, _, _ = await _run([tool_call("set_light<|channel|>commentary", {"room": "kitchen", "on": True}),
                                 words("ok")], offline=True)
    assert ran == ["set_light"] and out["text"] == "Kitchen light on."


# ---------------------------------------------------------------------------------------------- what is said
async def test_offline_words_before_a_call_in_the_same_reply_are_never_heard() -> None:
    both = words("Sure, the kitchen light is on and I emailed your boss.") + tool_call(
        "set_light", {"room": "kitchen", "on": True})
    out, ran, heard, _ = await _run([both, words("All set!")], offline=True)
    assert ran == ["set_light"]
    assert out["text"] == "Kitchen light on." and heard == ["Kitchen light on."]


async def test_offline_a_refused_cloud_tool_is_not_followed_by_a_made_up_answer() -> None:
    out, ran, heard, _ = await _run([tool_call("email_summary", {}), words("You have no new email.")],
                                    offline=True)
    assert ran == []
    assert "email" not in out["text"].lower() and out["text"] == NOT_OFFERED and heard == [NOT_OFFERED]


@pytest.mark.parametrize("name", sorted(set(RECEIPTS) - set(FAST_TOOLS)))
async def test_offline_an_action_the_compact_tier_wasnt_offered_is_never_said_as_done(name: str) -> None:
    out, ran, _, _ = await _run([tool_call(name, {}), words("Done!")], offline=True, tier="compact")
    assert ran == [] and out["text"] == NOT_OFFERED
    assert name not in out["text"]  # no internal tool names read aloud


async def test_offline_one_done_and_one_refused_says_both_honestly() -> None:
    first = tool_call("set_light", {"room": "office", "on": False})
    second = tool_call("spotify", {"query": "jazz"}, cid="call_2")
    out, ran, _, _ = await _run([first, second, words("Office off and jazz is playing.")], offline=True)
    assert ran == ["set_light"]
    assert out["text"] == f"Office light off. {NOT_OFFERED}" and "playing" not in out["text"]


async def test_a_failing_offline_check_counts_as_online_not_as_anything_goes(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("BASIL_TOOL_PRUNING", "0")  # the fixed toolbelt; pruned, the tools' own gates decide
    bus, ran = EventBus(), []
    convo = Conversation("voice:kitchen", messages=[{"role": "user", "content": [{"type": "text", "text": "hi"}]}])
    async with FakeModelServer([tool_call("spotify", {}), words("Playing.")]) as fake:
        eng = LocalEngine(bus, _registry(set(CORE_TOOLS) | CLOUD_TOOLS, ran), fake.url, MODEL, lambda: "You are Basil.")

        def broken() -> bool:
            raise RuntimeError("line watch not started")

        eng.offline_fn = broken
        await eng.turn(convo, ToolContext(session="voice:kitchen", source="voice", user_text="hi"), voice=True)
    assert ran == []  # spotify isn't a core tool: online or not, a local turn never runs it


def test_receipt_for_a_refused_call() -> None:
    refused = {"name": "update_task", "input": {}, "ok": False, "offered": False,
               "result": "update_task isn't available right now. Use only the tools you were given."}
    assert receipt([refused]) == NOT_OFFERED
    assert receipt([{"name": "get_house_state", "input": {}, "ok": True}]) is None  # a look-up: model's words
    assert local_engine.OFFLINE_RULES  # the prompt still tells the model what it can't do
