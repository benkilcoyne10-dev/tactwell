"""Provider routing with mock providers only (a mock Claude client, a mock Ollama server; no network, no keys).

Four states: the connectivity probe off (online=None) vs a recorded offline result, each with Ollama ready and with
Ollama unavailable. For a conversation and an under-budget scheduled turn: the saved setting, the first provider
attempted and the provider the reply reports. A saved Local choice never spends a paid Claude call unless the user turned
`brain.claude_fallback` on. Documented intent: with the probe off (online=None) the line counts as up, so a saved
Claude choice tries Claude first (offline mode needs a recorded `online is False`)."""
from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from basil.app import BasilApp
from tests.conftest import FakeAnthropic, text_message
from tests.test_local_engine import FakeModelServer, words

TURNS = (("conversation", "chat", "rc-conv"), ("scheduled", "scheduler", "scheduler:rc"))


async def run(settings, clock, tmp_path, *, ollama_up: bool, online: bool | None, saved: str,  # type: ignore[no-untyped-def]
              fallback: bool = False) -> dict[str, dict[str, Any]]:
    async with FakeModelServer([words("Local reply.")] * 6, model="basil") as server:
        d = tmp_path / "d"
        s = dataclasses.replace(settings, data_dir=d, workspace_dir=d / "ws", skills_dir=d / "sk",
                                google_token=str(d / "gt.json"), garmin_tokenstore=str(d / "gtok"),
                                local_llm_url=server.url if ollama_up else "http://127.0.0.1:9/v1", local_llm_model="basil")
        claude = FakeAnthropic(script=[text_message("Claude reply.")] * 6)
        basil = BasilApp(s, claude, clock=clock, background=False, mcp_config={})
        await basil.start()
        try:
            assert basil.netwatch.online is None  # the probe starts off in a fresh store: nothing records a result
            basil.netwatch.online = online
            basil.db.set_setting("paid.unattended", "")  # routing as on an install from before the paid switch
            basil.db.set_setting("brain.mode", saved)
            basil.db.set_setting("brain.background", saved)
            if fallback:
                basil.db.set_setting("brain.claude_fallback", "on")
            order: list[str] = []
            loop, local = basil.brain._loop, basil.brain._local_turn

            async def seen_claude(*a: Any, **k: Any) -> Any:
                order.append("claude")
                return await loop(*a, **k)

            async def seen_local(*a: Any, **k: Any) -> Any:
                order.append("local")
                return await local(*a, **k)

            basil.brain._loop, basil.brain._local_turn = seen_claude, seen_local
            out: dict[str, dict[str, Any]] = {}
            for kind, source, session in TURNS:
                order.clear()
                before = len(claude.stream_calls)
                try:
                    reply = await basil.brain.ask("hello", session=session, source=source)
                    reported = reply.engine
                except Exception as exc:  # noqa: BLE001
                    reported = type(exc).__name__
                out[kind] = {"first": order[0] if order else "none", "reported": reported,
                             "claude_calls": len(claude.stream_calls) - before}
            return out
        finally:
            await basil.stop()


@pytest.mark.parametrize("online,saved,first", [
    (None, "claude", "claude"),    # probe off: unknown counts as online, so the saved Claude choice goes first
    (None, "local", "local"),
    (False, "claude", "local"),    # a recorded offline result sends everything local first
    (False, "local", "local"),
])
async def test_ollama_ready(settings, clock, tmp_path, online, saved, first) -> None:  # type: ignore[no-untyped-def]
    got = await run(settings, clock, tmp_path, ollama_up=True, online=online, saved=saved)
    for kind in ("conversation", "scheduled"):
        assert got[kind]["first"] == first and got[kind]["reported"] == first
        assert got[kind]["claude_calls"] == (1 if first == "claude" else 0)


@pytest.mark.parametrize("online", [None, False])
async def test_ollama_unavailable_saved_local_never_pays_claude(settings, clock, tmp_path, online) -> None:  # type: ignore[no-untyped-def]
    got = await run(settings, clock, tmp_path, ollama_up=False, online=online, saved="local")
    for kind in ("conversation", "scheduled"):
        assert got[kind]["claude_calls"] == 0 and got[kind]["first"] == "none"
        assert got[kind]["reported"] in ("ClaudeUnavailable",) or got[kind]["reported"] == "backup"


@pytest.mark.parametrize("online,calls", [(None, 1), (False, 0)])
async def test_ollama_unavailable_saved_local_pays_claude_only_when_allowed(settings, clock, tmp_path, online, calls) -> None:  # type: ignore[no-untyped-def]
    # a recorded offline result: no Claude call is even started, fallback or not (Dec 7: each one sat through the
    # DNS wait before failing)
    got = await run(settings, clock, tmp_path, ollama_up=False, online=online, saved="local", fallback=True)
    for kind in ("conversation", "scheduled"):
        assert got[kind]["claude_calls"] == calls
        if calls:
            assert got[kind]["first"] == "claude" and got[kind]["reported"] == "claude"
        else:
            assert got[kind]["reported"] in ("ClaudeUnavailable", "backup")


@pytest.mark.parametrize("online,first,calls", [(None, "claude", 1), (False, "none", 0)])
async def test_ollama_unavailable_saved_claude(settings, clock, tmp_path, online, first, calls) -> None:  # type: ignore[no-untyped-def]
    # probe off: Claude as saved. A recorded offline result means Claude can't be reached: no call is attempted.
    got = await run(settings, clock, tmp_path, ollama_up=False, online=online, saved="claude")
    for kind in ("conversation", "scheduled"):
        assert got[kind]["first"] == first and got[kind]["claude_calls"] == calls


async def test_the_fallback_switch_over_the_api(settings, clock, tmp_path) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.server import create_app

    d = tmp_path / "api"
    s = dataclasses.replace(settings, data_dir=d, workspace_dir=d / "ws", skills_dir=d / "sk",
                            google_token=str(d / "gt.json"), garmin_tokenstore=str(d / "gtok"))
    basil = BasilApp(s, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        assert (await (await client.get("/api/brain")).json())["claude_fallback"] is False  # off unless the user turns it on
        out = await (await client.post("/api/brain", json={"claude_fallback": True})).json()
        assert out["claude_fallback"] is True and basil.brain.claude_fallback()
        assert (await client.post("/api/brain", json={"claude_fallback": "yes"})).status == 400  # only a real true or false
        assert basil.brain.claude_fallback()  # and the refused post changed nothing
        out = await (await client.post("/api/brain", json={"claude_fallback": False})).json()
        assert out["claude_fallback"] is False
    finally:
        await client.close()
        await basil.stop()
