"""The local-first first run against the real Ollama on this PC: no fake server, no Claude key, nothing downloaded.

Skipped unless BASIL_REAL_OLLAMA=1, because it loads a model (memory, and up to a minute the first time):

    BASIL_REAL_OLLAMA=1 python -m pytest tests/test_localfirst_real.py -s

It needs Ollama running with at least one tool-capable model already pulled (the installer makes tactwell-fast).
"""
from __future__ import annotations

import dataclasses
import os

import aiohttp
import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil import localfirst, packs
from basil.brain.jobs import try_local

OLLAMA = "http://127.0.0.1:11434"
pytestmark = [pytest.mark.skipif(os.environ.get("BASIL_REAL_OLLAMA") != "1", reason="set BASIL_REAL_OLLAMA=1 to run"),
              pytest.mark.real_powershell]  # the hardware tier is read with two read-only Windows queries


async def _installed() -> list[str]:
    async with aiohttp.ClientSession() as s, s.get(f"{OLLAMA}/api/tags") as r:
        return sorted(m["name"] for m in (await r.json())["models"])


async def test_a_fresh_install_with_no_key_ends_up_answering_on_this_pc(settings, clock, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import asyncio

    from basil.app import BasilApp
    from basil.brain.hwtier import detect
    from basil.server import create_app

    monkeypatch.setenv(localfirst.ENV, "")
    monkeypatch.setenv(packs.ENV, "on")
    monkeypatch.setattr(packs, "_switched", set())
    monkeypatch.setattr(packs, "_at_start", None)
    before = await _installed()
    exe = localfirst.ollama_exe()
    assert exe, "Ollama isn't installed where the first run looks for it"
    # the defaults a new install starts with: Ollama on this PC, and a model name that isn't pulled here
    s = dataclasses.replace(settings, local_llm_url=f"{OLLAMA}/v1", local_llm_model="not-pulled-yet")
    basil = BasilApp(s, None, clock=clock, background=False, mcp_config={})
    await basil.start()
    basil.local_mind.hw = await asyncio.to_thread(detect)
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        assert not basil.brain.available and not await basil.local_mind.ready()
        first = await (await client.get("/api/packs")).json()
        assert first["show_picker"] is True
        picked = await (await client.post("/api/packs", json={"packs": ["fitness"]})).json()
        assert picked["hidden_tabs"] == ["Home", "Tasks"]

        out = await (await client.post("/api/local-first")).json()
        print(f"\nollama: {out['ollama']} ({os.path.basename(exe)}), tier {basil.local_mind.hw.get('tier')}")
        print("tried:", [(t["model"], t["ok"], t.get("load_s"), t.get("write_tps")) for t in out["tried"]])
        print("say:", out["say"])
        assert out["ok"], out
        assert out["jobs"] is True and os.environ[localfirst.ENV] == "on"
        assert (basil.brain.mode(), basil.brain.background_mode()) == ("local", "local")
        assert await basil.local_mind.ready()

        job = await try_local(basil.brain, "proof", "Answer in five words or fewer.", "What colour is a clear daytime sky?")
        print("a text job, on this PC:", job)
        assert job and "blue" in job.lower()
        reply = await basil.brain.ask("What is two plus two? Answer with one word.", session="zz-proof", source="hud")
        print(f"a conversation turn ({reply.engine}):", reply.text)
        assert reply.engine == "local" and reply.text.strip()
        print("online:", [(r["name"], r["on"]) for r in out["online"]])
        assert not any(r["on"] for r in out["online"])
    finally:
        await client.close()
        await basil.stop()
    assert await _installed() == before  # nothing was downloaded or removed
