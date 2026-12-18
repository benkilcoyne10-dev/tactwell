"""A faster local brain (Dec 7, fix list item 5).

Dec 7: local voice replies took 137-143 s: gpt-oss-20b thinking at its default (medium) effort on a laptop CPU, at a
16k context. Now:

* gpt-oss answers voice turns at low reasoning effort (``think: "low"`` on Ollama's own API; it can't switch
  thinking off);
* a small tool-using model at a 4k context (Qwen3-4B-Instruct-2507, which doesn't think) gets a compact turn: about
  a dozen offline tools, a short prompt, everything fitted to 4,096 tokens, and it stays loaded (keep_alive -1),
  instead of being treated like a chat-only model with no tools;
* config/ollama/tactwell-fast.Modelfile makes that model.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aiohttp import web

from basil.brain import local_engine
from basil.brain.engine import Conversation
from basil.brain.local_engine import FAST_TOOLS, LocalEngine, approx_tokens
from basil.skills.registry import Tool, ToolContext, ToolRegistry, obj_schema
from tests.test_local_engine import FakeModelServer, words

ROOT = Path(__file__).resolve().parents[1]


class Ollama(FakeModelServer):
    """The fake model server, plus Ollama's own /api/show and /api/generate."""

    def __init__(self, replies: list[Any], model: str, family: str, num_ctx: int, params: str = "") -> None:
        super().__init__(replies, model)
        self.family, self.num_ctx, self.params, self.generate = family, num_ctx, params, []
        self.caps = None  # caps None: an Ollama that doesn't list capabilities
        app = self.server.app
        app.router.add_post("/api/show", self.show)
        app.router.add_post("/api/generate", self.gen)

    async def show(self, request: web.Request) -> web.Response:
        body = {"parameters": f"num_ctx {self.num_ctx}\nstop \"<|end|>\"",
                "details": {"family": self.family, "parameter_size": self.params}}
        if self.caps is not None:
            body["capabilities"] = self.caps
        return web.json_response(body)

    async def gen(self, request: web.Request) -> web.Response:
        self.generate.append(await request.json())
        return web.json_response({})


def _registry() -> ToolRegistry:
    reg = ToolRegistry()

    async def run(a: dict[str, Any], c: Any) -> Any:
        return {"ok": True}

    for name in {*local_engine.CORE_TOOLS, *FAST_TOOLS}:
        reg.register(Tool(name, f"{name}: " + "does a thing in the house. " * 8, obj_schema(
            {"room": {"type": "string"}, "when": {"type": "string"}}), run))
    return reg


def _convo(text: str) -> Conversation:
    history = []
    for i in range(30):  # a long morning of talk: has to be cut to fit 4k
        history += [{"role": "user", "content": [{"type": "text", "text": f"question {i} " + "words " * 60}]},
                    {"role": "assistant", "content": [{"type": "text", "text": f"answer {i} " + "words " * 60}]}]
    history.append({"role": "user", "content": [{"type": "text", "text": text}]})
    return Conversation("voice:living_room", messages=history)


async def test_gpt_oss_answers_voice_at_low_effort(bus) -> None:  # type: ignore[no-untyped-def]
    async with Ollama([words("It's 34 out."), words("Sure.")], "gpt-oss:20b", "gptoss", 16384) as fake:
        eng = LocalEngine(bus, ToolRegistry(), fake.url, "gpt-oss:20b", lambda: "You are Basil.")
        await eng.turn(_convo("weather?"), ToolContext(session="v", source="voice", user_text="weather?"), voice=True)
        await eng.turn(_convo("weather?"), ToolContext(session="c", source="chat", user_text="weather?"))
    assert fake.requests[0].get("think") == "low"  # Ollama's own API takes the level as "think"
    assert "think" not in fake.requests[1]  # typed chat keeps the model's own default


async def test_other_models_get_no_effort_setting(bus) -> None:  # type: ignore[no-untyped-def]
    async with Ollama([words("Hi.")], "qwen3:14b", "qwen3", 16384) as fake:
        eng = LocalEngine(bus, ToolRegistry(), fake.url, "qwen3:14b", lambda: "S")
        await eng.turn(_convo("hi"), ToolContext(session="v", source="voice", user_text="hi"), voice=True)
    assert fake.requests[0].get("think") != "low" and "reasoning_effort" not in fake.requests[0]


async def test_a_4k_qwen3_gets_a_compact_turn_with_offline_tools(bus, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("BASIL_TOOL_PRUNING", "0")  # the fixed compact list; pruned: tests/test_tool_pruning.py
    model = "tactwell-fast"
    async with Ollama([words("Done, the kitchen light is on.")], model, "qwen3", 4096) as fake:
        eng = LocalEngine(bus, _registry(), fake.url, model, lambda: "You are Basil. " + "Persona. " * 2000)
        out = await eng.turn(_convo("turn on the kitchen light"),
                             ToolContext(session="v", source="voice", user_text="turn on the kitchen light"), voice=True)
        await eng.keep_warm()
    sent = fake.requests[0]
    names = [t["function"]["name"] for t in sent["tools"]]
    # the tool router (Dec 8) shows 5 to 10 of the compact tier's tools: the lights among them
    assert 5 <= len(names) <= 10 and set(names) <= set(FAST_TOOLS) and "set_light" in names
    assert not set(names) & local_engine.CLOUD_TOOLS
    used = approx_tokens(sent["messages"][0]["content"]) + sum(approx_tokens(m) for m in sent["messages"][1:])
    assert used + approx_tokens(sent["tools"]) + local_engine.MAX_TOKENS <= 4096  # as the engine counts it
    assert sent["messages"][-1]["content"].startswith("turn on the kitchen light")  # his words always kept
    assert out["text"]
    assert fake.generate and fake.generate[-1]["keep_alive"] == -1  # stays loaded: no reload on the next ask


async def test_a_4k_tool_model_of_another_family_gets_the_compact_turn(bus) -> None:  # type: ignore[no-untyped-def]
    # Dec 8 tool test: every tool-using model made with less than 16k gets the compact turn, whatever its family
    async with Ollama([words("Hello.")], "llama3.1:8b", "llama", 4096) as fake:
        fake.params = "8.0B"
        eng = LocalEngine(bus, _registry(), fake.url, "llama3.1:8b", lambda: "S")
        assert await eng.tier() == "compact"


async def test_llama32_and_gemma3_only_chat(bus) -> None:  # type: ignore[no-untyped-def]
    # weak at tools (llama3.2 3B: 2-4 of 33 on Dec 8) or without them (gemma3): never offered tools
    async with Ollama([words("Hi there.")], "llama3.2", "llama", 4096) as fake:
        fake.params = "3.2B"
        eng = LocalEngine(bus, _registry(), fake.url, "llama3.2", lambda: "S")
        assert await eng.tier() == "chat"
        out = await eng.turn(_convo("hi"), ToolContext(session="v", source="voice", user_text="hi"), voice=True)
    assert "tools" not in fake.requests[0] and out["text"] == "Hi there."
    async with Ollama([], "gemma3:4b", "gemma3", 8192) as fake:
        fake.caps = ["completion", "vision"]
        eng = LocalEngine(bus, _registry(), fake.url, "gemma3:4b", lambda: "S")
        assert await eng.tier() == "chat"


async def test_a_16k_llama32_copy_is_offered_no_tools(bus) -> None:  # type: ignore[no-untyped-def]
    # the installer's "tactwell" is llama3.2 made with a 16k context: big enough for every tool, too small to use them
    async with Ollama([words("Hello.")], "tactwell", "llama", 16384, "3.2B") as fake:
        eng = LocalEngine(bus, _registry(), fake.url, "tactwell", lambda: "S")
        await eng.turn(_convo("turn on the kitchen light"),
                       ToolContext(session="v", source="voice", user_text="turn on the kitchen light"), voice=True)
        assert await eng.tier("tactwell") == "chat"
    assert "tools" not in fake.requests[0]


async def test_the_picker_takes_a_compact_model(bus) -> None:  # type: ignore[no-untyped-def]
    async with Ollama([], "tactwell-fast", "qwen3", 4096) as fake:
        eng = LocalEngine(bus, ToolRegistry(), fake.url, "gpt-oss:20b", lambda: "S")
        assert await eng.tier("tactwell-fast") == "compact"
    async with Ollama([], "llama3.2", "llama", 4096, "3.2B") as fake:
        eng = LocalEngine(bus, ToolRegistry(), fake.url, "gpt-oss:20b", lambda: "S")
        assert await eng.tier("llama3.2") == "chat"


def test_the_fast_modelfile() -> None:
    text = (ROOT / "config" / "ollama" / "tactwell-fast.Modelfile").read_text()
    assert "FROM qwen3:4b-instruct-2507-q4_K_M" in text and "PARAMETER num_ctx 4096" in text
    assert json.dumps(FAST_TOOLS)  # a plain tuple of names
