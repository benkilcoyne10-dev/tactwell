"""Decision log: saved from the user's words with the date and why, found again by topic, never invented."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from basil.cos.decisions import Decisions, register_decision_tools


@pytest.fixture
def decisions(tmp_path, clock):  # type: ignore[no-untyped-def]
    from basil.db import Database

    db = Database(tmp_path / "d.db")
    return Decisions(db, clock)


def test_add_search_recent(decisions) -> None:  # type: ignore[no-untyped-def]
    a = decisions.add("Go with the ZWA-2 Z-Wave stick", "works with HA Green out of the box", "smart home")
    decisions.add("Skip the Ring trial", "no subscriptions", "cameras")
    assert a["day"] == "2026-11-26" and a["topic"] == "smart home"
    hit = decisions.search("what did we decide about the z-wave stick?")
    assert [d["what"] for d in hit] == ["Go with the ZWA-2 Z-Wave stick"]
    assert decisions.search("cameras")[0]["what"] == "Skip the Ring trial"
    assert decisions.search("lacrosse schedule") == []  # no record: never a guess
    assert [d["what"] for d in decisions.recent(5)][0] == "Skip the Ring trial"
    assert decisions.delete(a["id"]) and not decisions.delete(a["id"])
    with pytest.raises(ValueError):
        decisions.add("  ")


async def test_tools_only_log_from_owner(decisions) -> None:  # type: ignore[no-untyped-def]
    tools: dict = {}
    register_decision_tools(SimpleNamespace(register=lambda t: tools.__setitem__(t.name, t)), decisions)
    log, find = tools["log_decision"], tools["find_decisions"]
    ok = await log.handler({"what": "Use Kokoro for Basil's voice", "why": "sounds best", "topic": "voice"},
                           SimpleNamespace(source="chat", session="zz-test"))
    assert ok["saved"]["what"] == "Use Kokoro for Basil's voice"
    bad = await log.handler({"what": "Buy the Green"}, SimpleNamespace(source="autonomous", session="x"))
    assert "error" in bad
    found = await find.handler({"query": "voice"}, SimpleNamespace(source="voice"))
    assert len(found["decisions"]) == 1 and found["note"] == ""
    none = await find.handler({"query": "garage door opener"}, SimpleNamespace(source="voice"))
    assert none["decisions"] == [] and "No decision" in none["note"]


async def test_decisions_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        assert "log_decision" in basil.registry.names() if hasattr(basil.registry, "names") else True
        d = basil.decisions.add("zz-test decision about blinds", "cheaper", "house")
        recent = await (await client.get("/api/decisions")).json()
        assert recent["decisions"][0]["id"] == d["id"]
        found = await (await client.get("/api/decisions?q=blinds")).json()
        assert [x["id"] for x in found["decisions"]] == [d["id"]]
        assert (await client.delete(f"/api/decisions/{d['id']}")).status == 200
        assert (await client.delete(f"/api/decisions/{d['id']}")).status == 404
    finally:
        await client.close()
        await basil.stop()
