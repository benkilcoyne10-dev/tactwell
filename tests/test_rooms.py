"""Room modes by NFC tag: safe tiles only, timers from tiles only, and the sticker link."""
from __future__ import annotations

import copy

import pytest

from basil.rooms import FORBIDDEN_PROTOCOLS, ROOMS, room_list, room_state, start_tile_timer, tag_url, validate


def test_rooms_are_safe_by_construction() -> None:
    validate()
    for room in ROOMS.values():
        for tile in room["tiles"]:
            assert tile.get("protocol") not in FORBIDDEN_PROTOCOLS
            text = f"{tile['label']} {tile.get('prefill', '')}".lower()
            assert not any(w in text for w in ("unlock", "garage", "disarm", "door"))
    bad = copy.deepcopy(ROOMS)
    bad["gym"]["tiles"].append({"id": "out", "kind": "protocol", "label": "Out", "protocol": "leaving", "icon": "away"})
    with pytest.raises(ValueError, match="lock or garage"):
        validate(bad)
    bad = copy.deepcopy(ROOMS)
    bad["kitchen"]["tiles"][0]["seconds"] = 0
    with pytest.raises(ValueError, match="out of range"):
        validate(bad)


def test_tag_links() -> None:
    assert tag_url("gym") == "/?room=gym"
    assert tag_url("gym", "https://basil.tail1234.ts.net/") == "https://basil.tail1234.ts.net/?room=gym"
    assert [r["key"] for r in room_list()] == ["gym", "kitchen"]


def test_timers_only_from_a_rooms_own_tiles(db, bus, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.tools.reminders import ReminderService

    rem = ReminderService(db, bus, clock)
    t = start_tile_timer("gym", "rest90", rem, clock)
    assert t["kind"] == "timer" and t["text"] == "Rest 1:30" and 1.4 <= t["due_in_min"] <= 1.5
    k = start_tile_timer("kitchen", "t10", rem, clock)
    assert k["text"] == "Kitchen 10 min"
    with pytest.raises(ValueError):
        start_tile_timer("gym", "lift", rem, clock)  # not a timer tile
    with pytest.raises(ValueError):
        start_tile_timer("gym", "rest9999", rem, clock)
    with pytest.raises(KeyError):
        start_tile_timer("garage", "open", rem, clock)
    rem.add("Call Mom", "in 2 hours")  # a reminder, not a timer: not on the room screen
    state = room_state("gym", rem, clock)
    assert [x["label"] for x in state["timers"]] == ["Rest 1:30", "Kitchen 10 min"]
    assert state["timers"][0]["left_s"] == 90 and state["tag_url"] == "/?room=gym"


async def test_room_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        assert len((await (await client.get("/api/rooms")).json())["rooms"]) == 2
        r = await client.post("/api/rooms/kitchen/timer", json={"tile": "t5"})
        assert r.status == 201 and (await r.json())["text"] == "Kitchen 5 min"
        state = await (await client.get("/api/rooms/kitchen")).json()
        assert state["timers"][0]["label"] == "Kitchen 5 min" and state["label"] == "Kitchen"
        assert state["shopping"] == []
        basil.shopping.add(["milk", "eggs"])
        assert (await (await client.get("/api/rooms/kitchen")).json())["shopping"] == ["milk", "eggs"]
        assert (await (await client.get("/api/shopping")).json())["shopping"] == ["milk", "eggs"]
        assert (await (await client.post("/api/shopping/remove", json={"item": "milk"})).json())["shopping"] == ["eggs"]
        await basil.named_lists.create("packing")
        await basil.named_lists.add("packing", ["socks", "charger"])
        assert (await (await client.get("/api/shopping")).json())["lists"] == {"packing": ["socks", "charger"]}
        gone = await client.post("/api/shopping/remove", json={"item": "socks", "list": "packing"})
        assert (await gone.json()) == {"shopping": ["eggs"], "lists": {"packing": ["charger"]}}
        assert "shopping" not in await (await client.get("/api/rooms/gym")).json()
        assert (await client.get("/api/rooms/attic")).status == 404
        assert (await client.post("/api/rooms/gym/timer", json={"tile": "music"})).status == 400
    finally:
        await client.close()
        await basil.stop()
