"""Audit of Nov 29, S1 (the last part): while a PC command or a skill Basil started is running, a call from this PC
can't press Confirm, approve a skill or answer the builder. Nothing is executed: the counters are set by hand."""
from __future__ import annotations

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.server import create_app
from tests.conftest import FakeAnthropic


@pytest.fixture
async def served(settings, clock):  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    yield basil, client
    await client.close()
    await basil.stop()


@pytest.mark.parametrize("busy", ["pc", "skills"])
async def test_confirm_waits_while_basils_own_code_runs(served, busy: str) -> None:  # type: ignore[no-untyped-def]
    basil, client = served
    ran: list[str] = []

    async def go() -> str:
        ran.append("ran")
        return "done"

    action = basil.confirmations.request("pc_command", "run on this PC: Remove-Item x", {}, go)
    getattr(basil, busy).running = 1
    assert (await client.post(f"/api/confirmations/{action.id}/confirm", json={})).status == 409
    assert (await client.post("/api/skills/anything/approve", json={})).status == 409
    assert (await client.post("/api/unblock", json={"id": "x", "answer": "yes"})).status == 409
    assert ran == []
    getattr(basil, busy).running = 0
    assert (await client.post(f"/api/confirmations/{action.id}/confirm", json={})).status == 200 and ran == ["ran"]


async def test_the_counter_follows_a_command(settings) -> None:  # type: ignore[no-untyped-def]
    from basil.pc import PC

    pc = PC(None)
    seen: list[int] = []

    async def fake_exec(*a, **kw):  # type: ignore[no-untyped-def]
        seen.append(pc.running)
        raise OSError("no powershell here")

    import asyncio

    real = asyncio.create_subprocess_exec
    asyncio.create_subprocess_exec = fake_exec  # type: ignore[assignment]
    try:
        with pytest.raises(OSError):
            await pc.execute("Get-Date")
    finally:
        asyncio.create_subprocess_exec = real  # type: ignore[assignment]
    assert seen == [1] and pc.running == 0
