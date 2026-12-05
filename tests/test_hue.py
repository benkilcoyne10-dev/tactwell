"""Hue against a fake bridge on 127.0.0.1: button pairing, rooms, light commands. No real bridge."""
from __future__ import annotations

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from basil.config import Settings
from basil.events import EventBus
from basil.hal import hue
from basil.hal.factory import _live_home
from basil.hal.offline import HouseOffline, NoHome


def bridge(presses_after: int = 1) -> tuple[web.Application, list]:
    seen: list = []
    tries = [0]

    async def pair(request):
        tries[0] += 1
        if tries[0] <= presses_after:
            return web.json_response([{"error": {"type": 101, "description": "link button not pressed"}}])
        return web.json_response([{"success": {"username": "made-up-key"}}])

    async def get(request):
        assert request.headers["hue-application-key"] == "made-up-key"
        data = {"light": [{"id": "l1", "owner": {"rid": "d1"}, "metadata": {"name": "Ceiling"},
                           "on": {"on": False}, "dimming": {"brightness": 40.0}, "color": {}},
                          {"id": "l2", "owner": {"rid": "d2"}, "metadata": {"name": "Hall lamp"},
                           "on": {"on": True}, "dimming": {"brightness": 100.0}}],
                "room": [{"metadata": {"name": "Living Room"}, "children": [{"rid": "d1"}]}]}
        return web.json_response({"errors": [], "data": data[request.match_info["kind"]]})

    async def put(request):
        seen.append((request.match_info["id"], await request.json()))
        return web.json_response({"errors": [], "data": []})

    app = web.Application()
    app.router.add_post("/api", pair)
    app.router.add_get("/clip/v2/resource/{kind}", get)
    app.router.add_put("/clip/v2/resource/light/{id}", put)
    return app, seen


async def test_pair_by_button_then_run_the_lights(tmp_path) -> None:
    app, seen = bridge()
    async with TestServer(app) as server:
        base = str(server.make_url("")).rstrip("/")
        await hue.pair("192.168.1.20", tmp_path, base=base, poll_s=0.01)
        saved = hue.load(tmp_path)
        assert saved == {"host": "192.168.1.20", "key": "made-up-key", "sha256": ""}
        home = hue.HueHome(EventBus(), saved, base=base)
        state = await home.get_state()
        assert state["rooms"]["living_room"]["light"] == {"on": False, "brightness": 40, "color": "warm"}
        assert state["rooms"]["hall_lamp"]["light"]["on"] and state["locks"] == {}
        await home.set_light("Living room", brightness=60, color="blue")
        await home.set_light("hall_lamp", on=False)
        assert seen == [("l1", {"on": {"on": True}, "dimming": {"brightness": 60},
                                "color": {"xy": {"x": 0.167, "y": 0.04}}}),
                        ("l2", {"on": {"on": False}})]
        with pytest.raises(HouseOffline):
            await home.set_lock("front", True)
        with pytest.raises(ValueError):
            await home.set_light("attic", on=True)
        await home.stop()


async def test_no_button_press_saves_nothing_and_only_home_addresses(tmp_path) -> None:
    app, _ = bridge(presses_after=10_000)
    async with TestServer(app) as server:
        with pytest.raises(hue.HueError, match="button"):
            await hue.pair("x", tmp_path, base=str(server.make_url("")).rstrip("/"), wait_s=0.05, poll_s=0.01)
    assert hue.load(tmp_path) is None
    for host in ("8.8.8.8", "bridge.example.com"):
        with pytest.raises(hue.HueError):
            await hue.pair(host, tmp_path)


def test_a_paired_bridge_is_the_live_house_without_home_assistant(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    settings = Settings(hardware_mode="live", data_dir=tmp_path)
    assert isinstance(_live_home(settings, EventBus()), NoHome)
    (tmp_path / hue.FILE).write_text('{"host": "192.168.1.20", "key": "k", "sha256": "' + "ab" * 32 + '"}')
    assert isinstance(_live_home(settings, EventBus()), hue.HueHome)
