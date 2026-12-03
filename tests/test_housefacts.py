"""House facts: The user fills them once; Basil answers only from what he wrote; no passwords."""
from __future__ import annotations

from datetime import datetime

import pytest

from basil.clock import Clock
from basil.cos.housefacts import FACTS, HouseFacts, register_house_fact_tools
from basil.skills.registry import ToolContext, ToolRegistry
from tests.conftest import CHICAGO


def facts(db) -> HouseFacts:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 12, 2, 18, 30, tzinfo=CHICAGO))
    return HouseFacts(db, clock)


def test_fill_lookup_and_clear(db) -> None:  # type: ignore[no-untyped-def]
    hf = facts(db)
    assert hf.list()["filled"] == 0 and hf.list()["total"] == len(FACTS)
    out = hf.set("water_shutoff", "Basement, north wall, behind the water heater")
    assert out["filled"] == 1 and out["facts"][0]["at"] == "2026-12-02T18:30-06:00"
    ans = hf.lookup("Basil, where's the water shutoff?")
    assert ans["text"] == "Water main shutoff: Basement, north wall, behind the water heater"
    hf.set("furnace_filter", "16x25x1, MERV 8")
    assert hf.lookup("what size furnace filter do I buy")["key"] == "furnace_filter"  # longest phrase wins
    assert hf.lookup("when was the furnace serviced")["key"] == "furnace"
    assert hf.lookup("where's the breaker panel")["text"] == "Breaker panel isn't filled in yet. It's on Home → House facts."
    assert hf.lookup("what's the weather")["found"] is False
    assert hf.set("water_shutoff", "")["filled"] == 1


def test_rejects_unknown_keys_and_secrets(db) -> None:  # type: ignore[no-untyped-def]
    hf = facts(db)
    with pytest.raises(KeyError):
        hf.set("garage_code", "x")
    with pytest.raises(ValueError):
        hf.set("wifi_router", "Office closet, password: hunter22")
    db.set_setting("house.facts", "[oops")
    assert hf.list()["filled"] == 0


async def test_tools(db) -> None:  # type: ignore[no-untyped-def]
    hf = facts(db)
    reg = ToolRegistry()
    register_house_fact_tools(reg, hf)
    ctx = ToolContext(source="voice")
    assert (await reg.get("house_fact_set").handler({"key": "trash_day", "value": "Tuesday"}, ctx))["saved"]
    ans = await reg.get("house_facts").handler({"question": "when is trash day"}, ctx)
    assert ans["text"] == "Trash and recycling day: Tuesday" and "never guess" in ans["note"]
    assert (await reg.get("house_facts").handler({}, ctx))["filled"] == 1
    assert "error" in await reg.get("house_fact_set").handler({"key": "nope", "value": "x"}, ctx)
    assert "error" in await reg.get("house_fact_set").handler({"key": "wifi_router", "value": "pin 1234"}, ctx)


async def test_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        client = TestClient(TestServer(create_app(basil)))
        await client.start_server()
        try:
            assert (await (await client.get("/api/house/facts")).json())["filled"] == 0
            out = await (await client.post("/api/house/facts/breaker_panel", json={"value": "Garage, left of the door"})).json()
            assert out["filled"] == 1
            assert (await client.post("/api/house/facts/nope", json={"value": "x"})).status == 404
            assert (await client.post("/api/house/facts/wifi_router", json={"value": "password=abc"})).status == 400
        finally:
            await client.close()
    finally:
        await basil.stop()
