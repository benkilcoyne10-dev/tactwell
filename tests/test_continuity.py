"""Walk-In Continuity: off by default, phone-to-desk and desk-to-phone handoff, ticket security, no silent actions."""
from __future__ import annotations

from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.server import create_app
from tests.conftest import FakeAnthropic


async def _enable(api, scene: str = "none") -> None:  # type: ignore[no-untyped-def]
    api.basil.switchboard.set("continuity", "on")
    if scene != "none":
        api.basil.switchboard.set("continuity_scene", scene)
        api.basil.switchboard.set("continuity_room", "living_room")


async def _seed(basil: BasilApp) -> dict[str, Any]:
    basil.memory.log_episode("voice:phone", "user", "Prep the 2 PM notes for the board call")
    basil.memory.log_episode("voice:phone", "assistant", "The 2 PM notes are ready.")
    task = await basil.board.add("Send the board notes", state="waiting_on_you",
                                 question="Send the draft?", default_answer="Hold it")
    loop = await basil.loops.add("Board pack from Sam", who="Sam", direction="owed_to_me")

    async def boom() -> None:
        raise AssertionError("handoff must never run a pending confirmation")

    pending = basil.confirmations.request("unlock", "Unlock the front door", {"door": "front"}, boom)
    return {"task": task, "loop": loop, "pending": pending}


def _house_safe(state: dict[str, Any]) -> None:
    assert all(lock.get("locked") is True for lock in (state.get("locks") or {}).values())
    assert (state.get("garage") or {}).get("open") is False


async def test_continuity_is_off_by_default(api) -> None:  # type: ignore[no-untyped-def]
    basil = api.basil
    assert basil.continuity.enabled() is False
    assert basil.switchboard.values()["continuity"] == "off"
    assert basil.switchboard.values()["continuity_auto"] == "off"
    before = list(basil.hardware.speakers.history)
    lights = (await basil.hardware.home.get_state())["rooms"]["living_room"]["light"]["on"]

    got = await (await api.get("/api/continuity")).json()
    assert got["enabled"] is False and got["mode"] == ""

    desk = await api.post("/api/continuity/desk", json={"how": "tap"})
    phone = await api.post("/api/continuity/phone", json={"how": "tap"})
    assert desk.status == 409 and phone.status == 409
    assert (await desk.json())["reason"] == "off"

    await basil.bus.publish("presence.changed", {"state": "home", "previous": "away"})
    await basil.bus.publish("device.changed", {"kind": "pc", "id": "pc", "state": {"active": False}})
    assert basil.continuity.mode() == ""
    assert basil.hardware.speakers.history == before
    assert (await basil.hardware.home.get_state())["rooms"]["living_room"]["light"]["on"] is lights
    assert basil.continuity.pocket() is False


async def test_phone_to_desk_handoff_moves_context_speaks_and_can_light_the_desk(api) -> None:  # type: ignore[no-untyped-def]
    basil = api.basil
    await _enable(api, scene="focus")
    seeded = await _seed(basil)
    seen: list[dict[str, Any]] = []

    async def catch(event):  # type: ignore[no-untyped-def]
        seen.append(event.data)

    basil.bus.subscribe("continuity.desk", catch)
    r = await api.post("/api/continuity/desk", json={"how": "tap"})
    assert r.status == 200
    body = await r.json()
    assert body["ok"] is True and body["mode"] == "desk"
    assert body["context"]["topic"].startswith("Prep the 2 PM notes")
    assert any(t["title"] == "Send the board notes" for t in body["context"]["tasks"])
    assert any(lp["what"] == "Board pack from Sam" for lp in body["context"]["loops"])
    assert any(p["id"] == seeded["pending"].id for p in body["context"]["pending"])
    assert body["line"].startswith("Welcome back")
    assert "approval" in body["line"]
    assert basil.hardware.speakers.history[-1]["text"] == body["line"]
    light = (await basil.hardware.home.get_state())["rooms"]["living_room"]["light"]
    assert light["on"] is True and light["brightness"] == 85
    assert body["scene"]["mood"] == "focus" and "living_room" in body["scene"]["applied"]
    assert seen and seen[0]["context"]["topic"].startswith("Prep the 2 PM notes")
    events = basil.bus.history("continuity.desk")
    assert events and events[-1].data["line"] == body["line"]
    pending = basil.confirmations.list_pending()
    assert [p.id for p in pending] == [seeded["pending"].id]
    _house_safe(await basil.hardware.home.get_state())


async def test_desk_lighting_stays_off_unless_the_user_picked_a_scene(api) -> None:  # type: ignore[no-untyped-def]
    basil = api.basil
    await _enable(api, scene="none")
    before = (await basil.hardware.home.get_state())["rooms"]["living_room"]["light"]["on"]
    r = await api.post("/api/continuity/desk", json={})
    assert r.status == 200
    assert (await r.json())["scene"] is None
    assert (await basil.hardware.home.get_state())["rooms"]["living_room"]["light"]["on"] is before


async def test_desk_to_phone_pocket_mode_hushes_the_speaker_and_returns_context(api) -> None:  # type: ignore[no-untyped-def]
    basil = api.basil
    await _enable(api)
    seeded = await _seed(basil)
    basil.notifier.fold_window_s = 0
    await api.post("/api/continuity/desk", json={})
    spoken_before = len(basil.hardware.speakers.history)

    r = await api.post("/api/continuity/phone", json={"how": "tap"})
    assert r.status == 200
    body = await r.json()
    assert body["ok"] is True and body["mode"] == "pocket" and body["hushed"] is True
    assert any(t["title"] == "Send the board notes" for t in body["context"]["tasks"])
    assert any(lp["what"] == "Board pack from Sam" for lp in body["context"]["loops"])
    assert any(p["id"] == seeded["pending"].id for p in body["context"]["pending"])
    assert basil.continuity.pocket() is True

    hushed = await basil.hardware.speakers.speak(None, "A quiet aside that can wait")
    assert hushed.get("spoken") is False and hushed.get("pocket") is True
    assert len(basil.hardware.speakers.history) == spoken_before

    note = await basil.notifier.notify("checkin", "The board pack is still open.", speak=True, push=False)
    assert note["spoken"] is False
    assert len(basil.hardware.speakers.history) == spoken_before

    urgent = await basil.notifier.notify("alert", "Water on the kitchen floor.", urgent=True, speak=True, push=False)
    assert urgent["urgent"] is True
    # urgent alerts still reach the speaker path (voice/HAL); pocket mode only hushes non-urgent chatter
    pocket_status = await (await api.get("/api/continuity")).json()
    assert pocket_status["mode"] == "pocket"
    assert pocket_status["context"]["pending"]
    pending = basil.confirmations.list_pending()
    assert [p.id for p in pending] == [seeded["pending"].id]
    _house_safe(await basil.hardware.home.get_state())


async def test_presence_and_idle_hooks_run_only_after_opt_in(api) -> None:  # type: ignore[no-untyped-def]
    basil = api.basil
    await _enable(api)
    await basil.bus.publish("presence.changed", {"state": "away", "previous": "home"})
    assert basil.continuity.mode() == ""
    basil.switchboard.set("continuity_auto", "on")
    await basil.bus.publish("presence.changed", {"state": "away", "previous": "home"})
    assert basil.continuity.mode() == "pocket"
    await basil.bus.publish("presence.changed", {"state": "home", "previous": "away"})
    assert basil.continuity.mode() == "desk"
    await basil.bus.publish("device.changed", {"kind": "pc", "id": "pc", "state": {"active": False}})
    assert basil.continuity.mode() == "pocket"
    await basil.bus.publish("device.changed", {"kind": "pc", "id": "pc", "state": {"active": True}})
    assert basil.continuity.mode() == "desk"


async def test_handoff_never_confirms_unlocks_or_opens(api) -> None:  # type: ignore[no-untyped-def]
    basil = api.basil
    await _enable(api, scene="work")
    seeded = await _seed(basil)
    await api.post("/api/continuity/desk", json={})
    await api.post("/api/continuity/phone", json={})
    await api.post("/api/continuity/desk", json={})
    assert [p.id for p in basil.confirmations.list_pending()] == [seeded["pending"].id]
    house = await basil.hardware.home.get_state()
    _house_safe(house)
    assert house["locks"]["front"]["locked"] is True


async def test_tickets_cannot_read_or_write_continuity_and_remote_needs_the_token(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    settings.api_token = "s3cret-token"
    app = BasilApp(settings, client=fake_client, background=False, mcp_config={})
    await app.start()
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    remote = {"Host": "pc.tail1.ts.net"}
    token = {**remote, "X-Basil-Token": "s3cret-token"}
    try:
        app.switchboard.set("continuity", "on")
        assert (await client.get("/api/continuity", headers=remote)).status == 401
        assert (await client.post("/api/continuity/desk", headers=remote, json={})).status == 401
        ticket = (await (await client.post("/api/ws-ticket", headers=token)).json())["ticket"]
        assert (await client.get(f"/api/continuity?ticket={ticket}", headers=remote)).status == 401
        assert (await client.post(f"/api/continuity/desk?ticket={ticket}", headers=remote, json={})).status == 401
        assert (await client.post(f"/api/continuity/phone?ticket={ticket}", headers=remote, json={})).status == 401
        ok = await client.get("/api/continuity", headers=token)
        assert ok.status == 200 and (await ok.json())["enabled"] is True
        desk = await client.post("/api/continuity/desk", headers=token, json={})
        assert desk.status == 200
        pending_before = list(app.confirmations.list_pending())
        await client.post("/api/continuity/phone", headers=token, json={})
        assert list(app.confirmations.list_pending()) == pending_before
        _house_safe(await app.hardware.home.get_state())
    finally:
        await client.close()
        await app.stop()


@pytest.mark.parametrize("path", ["/api/continuity/desk", "/api/continuity/phone"])
async def test_write_routes_stay_closed_to_link_tickets(settings, fake_client, path: str) -> None:  # type: ignore[no-untyped-def]
    settings.api_token = "s3cret-token"
    app = BasilApp(settings, client=fake_client, background=False, mcp_config={})
    await app.start()
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    remote = {"Host": "pc.tail1.ts.net"}
    try:
        ticket = (await (await client.post("/api/ws-ticket", headers={**remote, "X-Basil-Token": "s3cret-token"})).json())["ticket"]
        r = await client.post(f"{path}?ticket={ticket}", headers=remote, json={"how": "tap"})
        assert r.status == 401
    finally:
        await client.close()
        await app.stop()
