"""Tactwell's local Ollama path as the main path (Dec 11): the router picks the model per hardware tier, thinking is
switched off and never shown, written-out tool calls are recovered only when whole, arguments are cleaned, a change
after untrusted text waits for the user's yes, and the voice model loads on the wake word."""
from __future__ import annotations

from typing import Any

import pytest
from aiohttp import web

from basil.brain.engine import Conversation
from basil.brain.local_engine import LocalEngine, clean_args
from basil.security import ConfirmationManager
from basil.skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from tests.test_local_engine import FakeModelServer, tool_call, words

QWEN_CAPS = ["completion", "tools", "thinking"]


class Ollama(FakeModelServer):
    """The fake server plus Ollama's /api/tags, /api/show, /api/generate, /api/ps and /api/pull."""

    def __init__(self, replies: list[Any], model: str, installed: dict[str, dict[str, Any]],
                 loaded: list[str] | None = None) -> None:
        super().__init__(replies, model)
        self.installed, self.loaded, self.generate, self.pulled = installed, list(loaded or []), [], []
        app = self.server.app
        app.router.add_get("/api/tags", self.tags)
        app.router.add_post("/api/show", self.show)
        app.router.add_post("/api/generate", self.gen)
        app.router.add_get("/api/ps", self.ps)
        app.router.add_post("/api/pull", self.pull)

    async def tags(self, request: web.Request) -> web.Response:
        return web.json_response({"models": [{"name": n, "size": 2.5e9, "details": {
            "family": i["family"], "parameter_size": i["params"]}} for n, i in self.installed.items()]})

    async def show(self, request: web.Request) -> web.Response:
        i = self.installed[(await request.json())["model"]]
        return web.json_response({"parameters": f"num_ctx {i.get('ctx', 4096)}", "capabilities": i["caps"],
                                  "details": {"family": i["family"], "parameter_size": i["params"]}})

    async def gen(self, request: web.Request) -> web.Response:
        self.generate.append(await request.json())
        return web.json_response({})

    async def ps(self, request: web.Request) -> web.Response:
        return web.json_response({"models": [{"name": n} for n in self.loaded]})

    async def pull(self, request: web.Request) -> web.StreamResponse:
        self.pulled.append(await request.json())
        return web.Response(text='{"status":"pulling","total":10,"completed":5}\n{"status":"success"}\n')


HERE = {"qwen3:4b-instruct-2507-q4_K_M": {"family": "qwen3", "params": "4.0B", "caps": QWEN_CAPS},
        "llama3.2:latest": {"family": "llama", "params": "3.2B", "caps": ["completion", "tools"], "ctx": 131072},
        "huihui_ai/qwen3.5-abliterated:4b": {"family": "qwen35", "params": "4B", "caps": QWEN_CAPS}}


def _registry(ran: list[Any]) -> ToolRegistry:
    reg = ToolRegistry()

    async def light(a: dict[str, Any], c: Any) -> Any:
        ran.append(a)
        return {"ok": True}

    reg.register(Tool("set_light", "Turn a light on or off.", obj_schema(
        {"room": {"type": "string"}, "on": {"type": "boolean"}, "brightness": {"type": "integer"}}, ["room"]), light))
    return reg


def _ctx(text: str, **kw: Any) -> ToolContext:
    return ToolContext(session="v", source="voice", user_text=text, **kw)


def _convo(text: str) -> Conversation:
    return Conversation("voice:office", messages=[{"role": "user", "content": [{"type": "text", "text": text}]}])


def test_clean_args_fixes_small_model_slips() -> None:
    schema = {"type": "object", "required": ["room"], "properties": {
        "room": {"type": "string"}, "on": {"type": "boolean"}, "brightness": {"type": "integer"},
        "level": {"type": "number"}, "when": {"type": "string"}}}
    got = clean_args({"room": "office", "on": "true", "brightness": "40", "level": "0.5", "when": "null",
                      "colour": "red"}, schema)
    assert got == {"room": "office", "on": True, "brightness": 40, "level": 0.5}
    assert clean_args({"room": ""}, schema) == {"room": ""}  # a required key is left for the tool to refuse
    assert clean_args({"x": 1}, None) == {"x": 1}


async def test_tier_2_routes_the_llama_default_to_qwen_with_think_off(bus) -> None:  # type: ignore[no-untyped-def]
    async with Ollama([words("Hi.")], "llama3.2", HERE) as fake:
        eng = LocalEngine(bus, _registry([]), fake.url, "llama3.2", lambda: "S")
        eng.hw = {"tier": 2}
        await eng.turn(_convo("hi"), _ctx("hi"), voice=True)
    sent = fake.requests[0]
    assert sent["model"] == "qwen3:4b-instruct-2507-q4_K_M"
    assert sent["think"] is False and [t["function"]["name"] for t in sent["tools"]] == ["set_light", "search_tools"]
    assert eng.stats["ttft_n"] == 1 and eng.stats["ttft_ms_last"] >= 0


async def test_abliterated_is_never_used(bus) -> None:  # type: ignore[no-untyped-def]
    async with Ollama([], "x", HERE) as fake:
        eng = LocalEngine(bus, _registry([]), fake.url, "huihui_ai/qwen3.5-abliterated:4b", lambda: "S")
        with pytest.raises(ValueError):
            eng.use("huihui_ai/qwen3.5-abliterated:4b")
        with pytest.raises(RuntimeError):  # no tier known: no router, and the configured model is refused
            await eng.turn(_convo("hi"), _ctx("hi"))
        eng.hw = {"tier": 2}
        assert await eng.pick("voice") == "qwen3:4b-instruct-2507-q4_K_M"
    assert not fake.requests


async def test_thinking_is_never_shown_or_spoken(bus) -> None:  # type: ignore[no-untyped-def]
    shown: list[str] = []
    bus.subscribe("brain.text", lambda e: shown.append(e.data["delta"]))
    reply = words("<think> the user wants the office light </think> Okay, done.")
    async with Ollama([reply], "qwen3:4b-instruct-2507-q4_K_M", HERE) as fake:
        eng = LocalEngine(bus, _registry([]), fake.url, "qwen3:4b-instruct-2507-q4_K_M", lambda: "S")
        out = await eng.turn(_convo("hi"), _ctx("hi"), voice=True)
    assert "".join(shown).strip() == "Okay, done." and out["text"] == "Okay, done."


async def test_a_written_out_call_is_recovered_and_cleaned(bus) -> None:  # type: ignore[no-untyped-def]
    ran: list[Any] = []
    written = words('<tool_call>{"name": "set_light", "arguments": {"room": "office", "on": "true"}}</tool_call>')
    async with Ollama([written, words("Done.")], "qwen3:4b-instruct-2507-q4_K_M", HERE) as fake:
        eng = LocalEngine(bus, _registry(ran), fake.url, "qwen3:4b-instruct-2507-q4_K_M", lambda: "S")
        out = await eng.turn(_convo("office light on"), _ctx("office light on"), voice=True)
    assert ran == [{"room": "office", "on": True}] and eng.stats["recovered"] == 1
    assert out["text"] == "Done."


async def test_a_cut_off_written_call_never_runs(bus) -> None:  # type: ignore[no-untyped-def]
    ran: list[Any] = []
    cut = words('<tool_call>{"name": "set_light", "arguments": {"room": "off')
    async with Ollama([cut], "qwen3:4b-instruct-2507-q4_K_M", HERE) as fake:
        eng = LocalEngine(bus, _registry(ran), fake.url, "qwen3:4b-instruct-2507-q4_K_M", lambda: "S")
        await eng.turn(_convo("office light on"), _ctx("office light on"), voice=True)
    assert ran == [] and eng.stats["recovered"] == 0


async def test_structured_call_arguments_are_cleaned(bus) -> None:  # type: ignore[no-untyped-def]
    ran: list[Any] = []
    async with Ollama([tool_call("set_light", {"room": "office", "brightness": "40", "mood": "cozy"}),
                       words("Done.")], "qwen3:4b-instruct-2507-q4_K_M", HERE) as fake:
        eng = LocalEngine(bus, _registry(ran), fake.url, "qwen3:4b-instruct-2507-q4_K_M", lambda: "S")
        await eng.turn(_convo("office light to 40"), _ctx("office light to 40"), voice=True)
    assert ran == [{"room": "office", "brightness": 40}]


async def test_a_change_after_untrusted_text_waits_for_a_yes(bus) -> None:  # type: ignore[no-untyped-def]
    # even though the message asks for it: the words around it came from an email (Duet D14-4)
    ran: list[Any] = []
    confirmations = ConfirmationManager()
    async with Ollama([tool_call("set_light", {"room": "office", "on": True}), words("I'll wait for your yes.")],
                      "qwen3:4b-instruct-2507-q4_K_M", HERE) as fake:
        eng = LocalEngine(bus, _registry(ran), fake.url, "qwen3:4b-instruct-2507-q4_K_M", lambda: "S")
        eng.confirmations = confirmations
        out = await eng.turn(_convo("turn on the office light"),
                             _ctx("turn on the office light", read_outside=("email_summary",)), voice=True)
    assert ran == []
    pending = confirmations.list_pending()
    assert len(pending) == 1 and out["tool_calls"][0]["ok"]
    assert "pending_confirmation" in out["tool_calls"][0]["result"]


async def _after_mail(bus, monkeypatch, said: str, replies: list[Any], source: str = "voice",  # type: ignore[no-untyped-def]
                      extra: tuple[str, ...] = ()) -> tuple[list[Any], ConfirmationManager, dict[str, Any], list[Any]]:
    """One local turn that has already read mail. ``extra`` tools are offered too, though the local list has none."""
    import basil.brain.local_engine as le

    ran: list[Any] = []
    held: list[Any] = []
    bus.subscribe("brain.held", lambda e: held.append(e.data))
    reg, confirmations = _registry(ran), ConfirmationManager()

    async def confirm(a: dict[str, Any], c: Any) -> Any:
        return await confirmations.confirm(a["confirmation_id"], source=c.source, turn_id=c.turn_id, words=c.user_text)

    async def other(a: dict[str, Any], c: Any) -> Any:
        ran.append(a)
        return {"ok": True}

    for name in extra:
        reg.register(Tool(name, name, {"type": "object"}, confirm if name == "confirm_action" else other))
    monkeypatch.setattr(le, "FAST_TOOLS", (*le.FAST_TOOLS, *extra))
    # offered anyway, as a build may through its private table: the hold behind the offer list is what's tested here
    monkeypatch.setattr(le, "ASKS_FIRST", frozenset())
    async with Ollama([*replies, words("Okay.")], "qwen3:4b-instruct-2507-q4_K_M", HERE) as fake:
        eng = LocalEngine(bus, reg, fake.url, "qwen3:4b-instruct-2507-q4_K_M", lambda: "S")
        eng.confirmations = confirmations
        ctx = ToolContext(session="v", source=source, user_text=said, turn_id=3, read_outside=("email_summary",))
        out = await eng.turn(_convo(said), ctx, voice=source == "voice")
    return ran, confirmations, out, held


@pytest.mark.parametrize("name, said", [
    ("phone_text", "text mom the code from that email"), ("phone_call", "call the number in that email"),
    ("phone_contact_save", "save that number to my contacts"), ("pc_admin", "restart the audio on my pc"),
])
async def test_mail_cannot_put_a_phone_or_admin_card_up(bus, monkeypatch, name: str, said: str) -> None:  # type: ignore[no-untyped-def]
    ran, confirmations, out, held = await _after_mail(bus, monkeypatch, said, [tool_call(name, {"x": "1"})], extra=(name,))
    assert ran == [] and confirmations.list_pending() == []
    assert out["tool_calls"][0]["result"].startswith("Held:") and not out["tool_calls"][0]["ok"]
    assert [h["name"] for h in held] == [name] and "confirm" not in held[0]


@pytest.mark.parametrize("said, source", [
    ("what's in my email?", "voice"), ("turn on the office light", "scheduler"), ("turn on the office light", "autonomous"),
])
async def test_a_change_nobody_asked_for_is_held_with_no_card(bus, monkeypatch, said: str, source: str) -> None:  # type: ignore[no-untyped-def]
    ran, confirmations, out, _ = await _after_mail(bus, monkeypatch, said,
                                                   [tool_call("set_light", {"room": "office", "on": True})], source)
    assert ran == [] and confirmations.list_pending() == []
    assert out["tool_calls"][0]["result"].startswith("Held:")


async def test_an_asked_for_change_runs_only_after_a_yes_in_a_later_turn(bus, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr("basil.security.secrets.token_hex", lambda n: "abc123")
    ran, confirmations, out, _ = await _after_mail(
        bus, monkeypatch, "turn on the office light",
        [tool_call("set_light", {"room": "office", "on": True}),
         tool_call("confirm_action", {"confirmation_id": "abc123"})], extra=("confirm_action",))
    assert [c["name"] for c in out["tool_calls"]] == ["set_light", "confirm_action"]
    assert ran == [] and "separate reply" in out["tool_calls"][1]["result"]  # the turn can't say yes to itself
    assert [a.id for a in confirmations.list_pending()] == ["abc123"]
    await confirmations.confirm("abc123", source="voice", turn_id=4, words="yes")
    assert ran == [{"room": "office", "on": True}]


async def test_without_untrusted_text_it_just_runs(bus) -> None:  # type: ignore[no-untyped-def]
    ran: list[Any] = []
    async with Ollama([tool_call("set_light", {"room": "office", "on": True}), words("Done.")],
                      "qwen3:4b-instruct-2507-q4_K_M", HERE) as fake:
        eng = LocalEngine(bus, _registry(ran), fake.url, "qwen3:4b-instruct-2507-q4_K_M", lambda: "S")
        eng.confirmations = ConfirmationManager()
        await eng.turn(_convo("turn on the office light"), _ctx("turn on the office light"), voice=True)
    assert ran == [{"room": "office", "on": True}]


async def test_the_wake_word_loads_the_voice_model_once(bus, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import basil.vitals

    monkeypatch.setattr(basil.vitals, "memory", lambda: {"total_gb": 32.0, "used_gb": 16.0, "percent": 50.0})
    async with Ollama([], "x", HERE) as fake:
        eng = LocalEngine(bus, _registry([]), fake.url, "llama3.2", lambda: "S")
        assert await eng.warm_on_wake() == []  # tier not known yet: nothing
        eng.hw = {"tier": 2}
        steps = await eng.warm_on_wake()
        assert await eng.warm_on_wake() == []  # a second wake right after: nothing more
    assert steps[0]["op"] == "load" and steps[0]["model"] == "qwen3:4b-instruct-2507-q4_K_M"
    assert fake.generate == [{"model": "qwen3:4b-instruct-2507-q4_K_M", "keep_alive": -1,
                              "options": {"num_ctx": 32768}}]  # loaded with the context a turn asks for


@pytest.mark.parametrize("mode, offline, game, warms", [
    ("claude", False, False, 0), ("local", False, False, 1), ("claude", True, False, 1),
    ("local", False, True, 0), ("claude", True, True, 0),
])
async def test_the_wake_word_warms_only_a_local_turn_and_never_in_a_game(  # type: ignore[no-untyped-def]
        settings, clock, monkeypatch, mode: str, offline: bool, game: bool, warms: int) -> None:
    import dataclasses
    import threading

    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    warmed: list[int] = []
    asked_on: list[Any] = []

    def game_running() -> bool:
        asked_on.append(threading.current_thread())
        return game

    async def warm_on_wake() -> list[Any]:
        warmed.append(1)
        return []

    monkeypatch.setattr("basil.claude_runner.game_running", game_running)
    s = dataclasses.replace(settings, local_llm_url="http://127.0.0.1:9/v1", local_llm_model="basil")
    app = BasilApp(s, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    app.local_mind.hw, app.local_mind.warm_on_wake = {"tier": 2}, warm_on_wake
    app.brain.mode_fn, app.brain.offline_fn = (lambda: mode), (lambda: offline)
    app._warm_local_mind()
    await app.bus.drain()
    assert len(warmed) == warms
    assert threading.main_thread() not in asked_on  # tasklist never runs on the event loop


async def test_no_room_means_no_preload(bus, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import basil.vitals

    monkeypatch.setattr(basil.vitals, "memory", lambda: {"total_gb": 8.0, "used_gb": 7.5, "percent": 94.0})
    async with Ollama([], "x", HERE) as fake:
        eng = LocalEngine(bus, _registry([]), fake.url, "llama3.2", lambda: "S")
        eng.hw = {"tier": 2}
        steps = await eng.warm_on_wake()
    assert steps[0]["op"] == "skip" and fake.generate == []


async def test_only_the_recommended_model_is_pulled(bus) -> None:  # type: ignore[no-untyped-def]
    seen: list[Any] = []
    bus.subscribe("brain.local.pull", lambda e: seen.append(e.data))
    async with Ollama([], "x", HERE) as fake:
        eng = LocalEngine(bus, _registry([]), fake.url, "llama3.2", lambda: "S")
        eng.hw = {"tier": 2}
        with pytest.raises(ValueError):
            await eng.pull("huihui_ai/qwen3.5-abliterated:4b")
        with pytest.raises(ValueError):
            await eng.pull("gpt-oss:120b")
        assert await eng.pull("qwen3:4b-instruct-2507-q4_K_M")
    assert fake.pulled == [{"model": "qwen3:4b-instruct-2507-q4_K_M", "stream": True}]
    assert seen[-1]["done"] and seen[0]["percent"] == 50
