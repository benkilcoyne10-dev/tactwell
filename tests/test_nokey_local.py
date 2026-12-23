"""A new install with no Anthropic key: what still works, and chat through a stand-in model server on this PC."""
from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from basil.app import NO_MODEL_REPLY, BasilApp
from basil.brand import assistant
from basil.config import Settings


class StandIn:
    """The part of Ollama's API a local turn uses. ``plan`` is what the "model" does next: a tool call or words."""

    def __init__(self) -> None:
        self.plan: list[Any] = []
        self.seen: list[dict[str, Any]] = []

    async def models(self, _: web.Request) -> web.Response:
        return web.json_response({"data": [{"id": "tactwell:latest"}]})  # the installer's name for its model

    async def warm(self, _: web.Request) -> web.Response:
        return web.json_response({})

    async def chat(self, request: web.Request) -> web.StreamResponse:
        self.seen.append(await request.json())
        step = self.plan.pop(0) if self.plan else "Hello from this PC."
        if isinstance(step, str):
            delta: dict[str, Any] = {"content": step}
        else:
            delta = {"tool_calls": [{"index": 0, "id": f"c{len(self.seen)}",
                                     "function": {"name": step[0], "arguments": json.dumps(step[1])}}]}
        out = web.StreamResponse()
        await out.prepare(request)
        await out.write(f"data: {json.dumps({'choices': [{'delta': delta}]})}\n\ndata: [DONE]\n\n".encode())
        return out


@pytest.fixture
def loopback_only(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every host name looked up or dialled while the test runs; anything off this PC fails."""
    hosts: list[str] = []
    real_lookup, real_connect = socket.getaddrinfo, socket.socket.connect

    def check(host: Any) -> None:
        hosts.append(str(host))
        if str(host) not in ("127.0.0.1", "localhost", "::1"):
            raise OSError(f"the test blocks {host}")

    def lookup(host: Any, *a: Any, **k: Any) -> Any:
        check(host)
        return real_lookup(host, *a, **k)

    def connect(self: socket.socket, address: Any) -> Any:
        if isinstance(address, tuple):
            check(address[0])
        return real_connect(self, address)

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    return hosts


async def fresh(tmp_path: Path, url: str) -> BasilApp:
    settings = Settings.from_env({
        "BASIL_DATA_DIR": str(tmp_path), "BASIL_SEED_PROFILE": str(tmp_path / "none.yaml"),
        "BASIL_MINDMAP_SEED": str(tmp_path / "none.json"), "BASIL_MCP_CONFIG": str(tmp_path / "mcp.json"),
        "BASIL_TTS": "browser", "BASIL_STT": "none", "BASIL_LOCAL_LLM_URL": url}, dotenv=None)
    app = BasilApp(settings, background=False, mcp_config={})
    await app.start()
    return app


async def test_with_no_model_the_reply_only_promises_what_works(tmp_path: Path, loopback_only: list[str]) -> None:
    app = await fresh(tmp_path, "")
    try:
        reply = await app.chat("how are you")
        assert reply["text"] == NO_MODEL_REPLY and reply["setup"] == "model"  # the screen's one button
        for said in ("hello", "Hi there!", f"good morning {assistant()}"):
            reply = await app.chat(said)
            assert reply["text"].startswith(f"Hello! I'm {assistant()}.") and reply["setup"] == "model", said
        assert (await app.chat("hello world peace"))["text"] == NO_MODEL_REPLY  # not a greeting to it
        for said in ("set a timer for 10 minutes", "remind me to call mom at 5pm", "add a task to buy milk",
                     "what time is it"):
            reply = await app.chat(said)
            assert not reply.get("offline") and reply["text"], said
        assert not [h for h in loopback_only if "anthropic" in h]
    finally:
        await app.stop()


async def test_a_local_model_chats_and_the_gates_still_hold(tmp_path: Path, loopback_only: list[str]) -> None:
    model = StandIn()
    server_app = web.Application()
    server_app.router.add_get("/v1/models", model.models)
    server_app.router.add_post("/v1/chat/completions", model.chat)
    server_app.router.add_post("/api/generate", model.warm)
    server = TestServer(server_app, host="127.0.0.1")
    await server.start_server()
    app = await fresh(tmp_path, f"http://127.0.0.1:{server.port}/v1")
    try:
        reply = await app.chat("how are you")
        assert reply["text"] == "Hello from this PC." and reply["engine"] == "local"

        # the local model isn't offered locks, so an unlock it names anyway is refused, not run or even queued
        # (before 0.1.5 it ran into the confirmation gate; brain/local_engine.py runs only offered tools now)
        model.plan = [("set_lock", {"door": "front", "locked": False}), "It's waiting for your yes."]
        reply = await app.chat("unlock the front door")
        call = reply["tool_calls"][0]
        assert call["name"] == "set_lock" and not call["ok"] and "isn't available" in call["result"], call
        assert not app.confirmations.list_pending()

        # after reading other people's words, a change nobody asked for is held
        tasks = "SELECT COUNT(*) AS n FROM tasks"
        before = app.db.one(tasks)["n"]
        model.plan = [("recall", {"query": "money"}), ("add_task", {"title": "wire the money"}), "Done."]
        reply = await app.chat("any thoughts on my savings?")
        held = reply["tool_calls"][1]
        assert held["name"] == "add_task" and not held["ok"] and held["result"].startswith("Held:"), held
        assert app.db.one(tasks)["n"] == before
        assert "<untrusted_content" in json.dumps(model.seen[-1]["messages"])

        # a long conversation is trimmed without a paid summary
        app.settings.max_history_messages = 2
        assert (await app.chat("tell me more"))["engine"] == "local"
        assert set(loopback_only) <= {"127.0.0.1", "localhost", "::1"}
    finally:
        await app.stop()
        await server.close()


@pytest.mark.parametrize(("status", "body", "says"), [
    (500, '{"error":{"message":"model requires more system memory (5.6 GiB) than is available (3.1 GiB)"}}', "enough free memory"),
    (404, '{"error":{"message":"model \\"tactwell\\" not found, try pulling it first"}}', "press Check"),
    (0, "", "Open Ollama"),  # it answered a moment ago and has been closed since
])
async def test_a_model_that_cannot_answer_says_why_in_plain_words(tmp_path: Path, loopback_only: list[str],
                                                                  status: int, body: str, says: str) -> None:
    """0.2.3 told people with no Claude account "I couldn't reach Claude" or showed them the raw error."""
    from aiohttp.test_utils import TestClient

    from basil.server import create_app

    async def broken(_: web.Request) -> web.Response:
        return web.Response(status=status, text=body, content_type="application/json")

    model, server_app = StandIn(), web.Application()
    server_app.router.add_get("/v1/models", model.models)
    server_app.router.add_post("/v1/chat/completions", broken)
    server_app.router.add_post("/api/generate", model.warm)
    server = TestServer(server_app, host="127.0.0.1")
    await server.start_server()
    app = await fresh(tmp_path, f"http://127.0.0.1:{server.port}/v1")
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    shown: list[dict[str, Any]] = []
    app.bus.subscribe("brain.error", lambda e: shown.append(e.data))
    try:
        if not status:
            assert await app.brain.local.ready()
            await server.close()
        error = (await (await client.post("/api/chat", json={"text": "tell me a story"})).json())["error"]
        assert says in error and "Error" not in error and "Claude" not in error
        assert shown == [{"session": "console", "error": error, "plain": True}]
    finally:
        await client.close()
        await app.stop()
        await server.close()
