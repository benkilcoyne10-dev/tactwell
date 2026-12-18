"""While a PC command or a skill Basil started is running, a call from this PC
can't press Confirm, approve a skill or answer the builder. Nothing is executed: the counters are set by hand."""
from __future__ import annotations

import asyncio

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


@pytest.mark.parametrize("busy", ["pc", "skills", "claude"])
async def test_confirm_waits_while_basils_own_code_runs(served, busy: str) -> None:  # type: ignore[no-untyped-def]
    basil, client = served
    ran: list[str] = []

    async def go() -> str:
        ran.append("ran")
        return "done"

    action = basil.confirmations.request("pc_command", "run on this PC: Remove-Item x", {}, go)
    if busy == "claude":
        basil.claude_inbox.root.mkdir(parents=True, exist_ok=True)
        (basil.claude_inbox.root / "claude.running").write_text("req-x")
    else:
        getattr(basil, busy).running = 1
    assert (await client.post(f"/api/confirmations/{action.id}/confirm", json={})).status == 409
    assert (await client.post("/api/skills/anything/approve", json={})).status == 409
    assert (await client.post("/api/unblock", json={"id": "x", "answer": "yes"})).status == 409
    assert (await client.post("/api/inbox/m1/1", json={"approve": True})).status == 409
    assert (await client.post("/api/inbox/m1/1/send", json={"to": "a@example.com"})).status == 409
    assert ran == []
    if busy == "claude":
        (basil.claude_inbox.root / "claude.running").unlink()
    else:
        getattr(basil, busy).running = 0
    assert (await client.post(f"/api/confirmations/{action.id}/confirm", json={})).status == 200 and ran == ["ran"]


async def test_the_counter_follows_a_command(settings) -> None:  # type: ignore[no-untyped-def]
    from basil.pc import PC

    pc = PC(None)
    seen: list[int] = []

    def fake_popen(*a, **kw):  # type: ignore[no-untyped-def]
        seen.append(pc.running)
        raise OSError("no powershell here")

    import subprocess

    real = subprocess.Popen
    subprocess.Popen = fake_popen  # type: ignore[assignment,misc]
    try:
        with pytest.raises(OSError):
            await pc.execute("Get-Date")
    finally:
        subprocess.Popen = real  # type: ignore[misc]
    assert seen == [1] and pc.running == 0


@pytest.mark.parametrize("path", ["/api/chat", "/api/voice/text", "socket"])
async def test_a_typed_or_spoken_yes_from_this_pc_waits_too(served, path: str) -> None:  # type: ignore[no-untyped-def]
    """SR13: the turn routes reach confirm() without the Confirm button, so the check lives there."""
    basil, client = served
    ran: list[str] = []

    async def go() -> str:
        ran.append("ran")
        return "done"

    async def say_it() -> None:
        action = basil.confirmations.request("pc_command", "run x", {}, go, session="voice:office")

        async def turn(*_a: object, **_k: object) -> None:
            await basil.confirmations.confirm(action.id, source="chat", turn_id=action.turn_id + 1, words="yes")

        if path == "socket":
            basil.brain.ask = turn
            async with client.ws_connect("/ws") as ws:
                await ws.send_json({"type": "chat", "text": "yes"})
                for _ in range(100):
                    if ran:
                        break
                    await asyncio.sleep(0.01)  # the socket turn is answered on its own time
        else:
            basil.brain.ask = basil.voice.handle_text = turn
            await client.post(path, json={"text": "yes"})

    basil.pc.running = 1
    await say_it()
    assert ran == []
    basil.pc.running = 0
    await say_it()
    assert ran == ["ran"]


async def test_inbox_approve_and_send_refuse_while_own_code_runs(served) -> None:  # type: ignore[no-untyped-def]
    from basil.security import OWN_CODE

    basil, _ = served
    basil.inbox.google = type("G", (), {"can_send": True})()
    token = OWN_CODE.set(lambda: True)  # a spoken "approve" in the inbox walk goes through decide()
    try:
        with pytest.raises(PermissionError, match="running on this PC"):
            await basil.inbox.decide("m1", 1, True)
        if basil.inbox.can_send:
            with pytest.raises(PermissionError, match="running on this PC"):
                await basil.inbox.send_draft("m1", 1)
    finally:
        OWN_CODE.reset(token)
