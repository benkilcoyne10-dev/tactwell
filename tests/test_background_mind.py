"""Background jobs on the local mind: check-ins, autonomous rounds and staff can go local-first while the user's own
turns stay on whichever mind he picked (the laptop's local model is too slow for a conversation)."""
from __future__ import annotations

import dataclasses

from aiohttp.test_utils import TestClient, TestServer

from basil.brain.local_engine import LocalEngine
from basil.skills.registry import ToolRegistry
from tests.conftest import FakeAnthropic, text_message
from tests.test_local_engine import FakeModelServer, make_brain, words


async def test_background_jobs_go_local_first_and_owner_stays_on_claude(settings, bus) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Claude here.")])
    async with FakeModelServer([words("Local check-in.")], model="basil") as fake:
        b = make_brain(settings, bus, claude, LocalEngine(bus, ToolRegistry(), fake.url, "basil", lambda: "S"),
                       "claude")
        b.background_fn = lambda: "local"
        job = await b.ask("anything need the user?", session="checkin", source="scheduler")
        mine = await b.ask("hi", session="s", source="chat")
    assert job.engine == "local" and job.text == "Local check-in."
    assert mine.engine == "claude" and len(claude.stream_calls) == 1


async def test_background_falls_back_to_claude_when_local_fails(settings, bus) -> None:  # type: ignore[no-untyped-def]
    claude = FakeAnthropic(script=[text_message("Claude covered it.")])
    async with FakeModelServer([500], model="basil") as fake:
        b = make_brain(settings, bus, claude, LocalEngine(bus, ToolRegistry(), fake.url, "basil", lambda: "S"),
                       "claude")
        b.background_fn = lambda: "local"
        b.claude_fallback_fn = lambda: True  # The user allows a paid fallback here
        reply = await b.ask("round", session="autonomous", source="autonomous")
    assert reply.engine == "claude" and reply.text == "Claude covered it."


def test_first_mind_rules(settings, bus) -> None:  # type: ignore[no-untyped-def]
    b = make_brain(settings, bus, FakeAnthropic(), None, "claude")
    assert b.background_mode() == "claude" and b.first_mind("scheduler") == "claude"  # off by default
    b.background_fn = lambda: "local"
    assert [b.first_mind(s) for s in ("scheduler", "autonomous", "staff")] == ["local"] * 3
    assert [b.first_mind(s) for s in ("chat", "voice", "hud", "skill")] == ["claude"] * 4
    assert b.first_mind("scheduler", prefer="claude") == "claude"  # a per-turn pick always wins
    b.background_fn = lambda: "gpt"  # junk falls back to Claude
    assert b.background_mode() == "claude"


def test_offline_every_turn_goes_local_first_when_there_is_a_local_mind(settings, bus) -> None:  # type: ignore[no-untyped-def]
    b = make_brain(settings, bus, FakeAnthropic(), LocalEngine(bus, ToolRegistry(), "http://127.0.0.1:1", "basil",
                                                               lambda: "S"), "claude")
    assert b.first_mind("chat") == "claude" and not b.is_offline()
    b.offline_fn = lambda: True
    assert [b.first_mind(s) for s in ("chat", "voice", "scheduler")] == ["local"] * 3
    assert b.first_mind("chat", prefer="claude") == "local"  # Claude can't be reached anyway
    b.offline_fn = lambda: 1 / 0  # a broken watch never strands him
    assert b.first_mind("chat") == "claude"
    nolocal = make_brain(settings, bus, FakeAnthropic(), None, "claude")
    nolocal.offline_fn = lambda: True
    assert nolocal.first_mind("chat") == "claude"  # no local mind: nothing to switch to
    b.background_fn = lambda: 1 / 0
    assert b.background_mode() == "claude"


async def test_the_switch_over_the_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.server import create_app

    s = dataclasses.replace(settings, local_llm_url="http://127.0.0.1:9/v1", local_llm_model="basil")
    basil = BasilApp(s, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        assert (await (await client.get("/api/brain")).json())["background"] == "claude"
        out = await (await client.post("/api/brain", json={"background": "local"})).json()
        assert out == {"mode": "claude", "background": "local"}  # The user's own pick is untouched
        assert basil.brain.first_mind("scheduler") == "local" and basil.brain.first_mind("chat") == "claude"
        assert (await client.post("/api/brain", json={"background": "gpt"})).status == 400
        assert (await client.post("/api/brain", json={})).status == 400
        assert (await (await client.get("/api/brain")).json())["background"] == "local"
    finally:
        await client.close()
        await basil.stop()
