"""The Local/Claude choice, as it really behaves: validate-before-save, split preferences, readiness vs quality,
and a local-first turn that never silently pays Claude while fallback is off."""
from __future__ import annotations

import dataclasses
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.brain.backup import ClaudeUnavailable
from basil.brain.local_engine import LocalEngine
from basil.skills.registry import ToolRegistry
from tests.conftest import FakeAnthropic, text_message
from tests.test_local_engine import FakeModelServer, make_brain, words


async def _api(settings, clock, url="http://127.0.0.1:9/v1"):  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.server import create_app

    s = dataclasses.replace(settings, local_llm_url=url, local_llm_model="basil")
    basil = BasilApp(s, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    return basil, client


async def test_a_rejected_brain_post_changes_nothing(settings, clock) -> None:  # type: ignore[no-untyped-def]
    basil, client = await _api(settings, clock)
    try:
        before = await (await client.get("/api/brain")).json()
        assert (before["mode"], before["background"], before["claude_fallback"]) == ("claude", "claude", False)
        for bad in ({"claude_fallback": True, "mode": "gpt"}, {"claude_fallback": True, "background": "x"},
                    {"claude_fallback": "yes"}, {"mode": "local", "claude_fallback": 1}):
            assert (await client.post("/api/brain", json=bad)).status == 400
            after = await (await client.get("/api/brain")).json()
            assert (after["mode"], after["background"], after["claude_fallback"]) == ("claude", "claude", False)
        ok = await (await client.post("/api/brain", json={"mode": "local", "claude_fallback": True})).json()
        assert ok == {"mode": "local", "background": "claude", "claude_fallback": True}
        assert before["haiku_jobs"] is False
        assert (await client.post("/api/brain", json={"haiku_jobs": "yes"})).status == 400
        assert (await (await client.post("/api/brain", json={"haiku_jobs": True})).json())["haiku_jobs"] is True
        assert (await (await client.get("/api/brain")).json())["haiku_jobs"] is True
    finally:
        await client.close()
        await basil.stop()


async def test_split_preference_scheduled_turn_follows_background_not_conversation(settings, bus) -> None:  # type: ignore[no-untyped-def]
    """conversation=Local, background=Claude, Ollama healthy: a scheduled turn goes to Claude, a chat turn to Local."""
    claude = FakeAnthropic(script=[text_message("Claude job.")])
    async with FakeModelServer([words("Local chat.")], model="basil") as fake:
        b = make_brain(settings, bus, claude, LocalEngine(bus, ToolRegistry(), fake.url, "basil", lambda: "S"), "local")
        b.background_fn = lambda: "claude"
        done: list[dict[str, Any]] = []
        bus.subscribe("brain.done", lambda e: done.append(e.data) or _noop())
        job = await b.ask("round", session="j", source="scheduler")
        chat = await b.ask("hi", session="c", source="chat")
    assert (job.engine, chat.engine) == ("claude", "local")
    assert len(claude.stream_calls) == 1 and len(fake.requests) == 1  # one call each, counted at the providers
    assert all("engine" in d for d in done)  # every event names its engine: nothing is assumed to be Claude
    assert [d["engine"] for d in done] == ["claude", "local"]


async def test_conversation_claude_background_local_routes_each_turn_to_its_own_mind(settings, clock, bus) -> None:  # type: ignore[no-untyped-def]
    """The reverse split, healthy providers, no override: chat goes to Claude, a scheduled turn to Local, fallback off.
    The saved choice reads back through the API on its own, whatever any evaluation says."""
    claude = FakeAnthropic(script=[text_message("Claude chat.")])
    async with FakeModelServer([words("Local job.")], model="basil") as fake:
        basil, client = await _api(settings, clock, fake.url)
        try:
            saved = await (await client.post("/api/brain", json={"mode": "claude", "background": "local"})).json()
            readback = await (await client.get("/api/brain")).json()  # asserted before and apart from any turn
            assert (saved["mode"], saved["background"]) == ("claude", "local")
            assert (readback["mode"], readback["background"], readback["claude_fallback"]) == ("claude", "local", False)
        finally:
            await client.close()
            await basil.stop()
        b = make_brain(settings, bus, claude, LocalEngine(bus, ToolRegistry(), fake.url, "basil", lambda: "S"), "claude")
        b.background_fn = lambda: "local"
        done: list[dict[str, Any]] = []
        bus.subscribe("brain.done", lambda e: done.append(e.data) or _noop())
        chat = await b.ask("hi", session="c", source="chat")
        job = await b.ask("round", session="j", source="scheduler")
    assert (chat.engine, job.engine) == ("claude", "local")
    assert len(claude.stream_calls) == 1 and len(fake.requests) == 1  # one call each, counted at the providers
    assert all("engine" in d for d in done) and [d["engine"] for d in done] == ["claude", "local"]


async def _noop() -> None:
    return None


async def test_endpoint_up_without_the_model_is_not_ready_and_local_first_never_pays_claude(settings, bus) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Claude must not run.")])
    async with FakeModelServer([words("x")], model="some-other-model") as fake:  # the server is up, "basil" isn't there
        local = LocalEngine(bus, ToolRegistry(), fake.url, "basil", lambda: "S")
        assert await local.ready() is False
        b = make_brain(settings, bus, claude, local, "local")
        with pytest.raises(ClaudeUnavailable):
            await b.ask("hi", session="s", source="chat")
    assert claude.stream_calls == [] and fake.requests == []


async def test_ready_model_with_failed_eval_still_saves_the_choice(settings, clock) -> None:  # type: ignore[no-untyped-def]
    """Readiness (the model answers) and quality (the eval verdict) are separate: a failed eval does not block saving."""
    import json

    async with FakeModelServer([], model="basil") as fake:
        basil, client = await _api(settings, clock, fake.url)
        try:
            (basil.settings.data_dir / "local_eval.json").write_text(json.dumps(
                {"model": "basil", "ready": False, "verdict": "not yet: 10% pass", "n": 10, "passed": 1}), encoding="utf-8")
            assert (await (await client.get("/api/brain")).json())["local"]["ready"] is True
            out = await (await client.post("/api/brain", json={"mode": "local"})).json()
            assert out["mode"] == "local"
        finally:
            await client.close()
            await basil.stop()


async def test_ready_then_local_turn_fails_with_fallback_off_is_an_error_not_a_paid_call(settings, bus) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Claude must not run.")])
    async with FakeModelServer([500], model="basil") as fake:  # ready, then the turn itself crashes
        b = make_brain(settings, bus, claude, LocalEngine(bus, ToolRegistry(), fake.url, "basil", lambda: "S"), "local")
        errors: list[Any] = []
        bus.subscribe("brain.error", lambda e: errors.append(e.data) or _noop())
        with pytest.raises(Exception):
            await b.ask("hi", session="s", source="chat")
        assert errors and claude.stream_calls == []
        b.claude_fallback_fn = lambda: True  # allowed: the same failure now falls to Claude, counted once
        fake.replies = [500]
        reply = await b.ask("hi again", session="s2", source="chat")
    assert reply.engine == "claude" and len(claude.stream_calls) == 1
