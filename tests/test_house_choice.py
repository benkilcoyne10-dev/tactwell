"""The first-run Home Assistant answer: each path, what it does to the house, and no network without a yes."""
from __future__ import annotations

import aiohttp
import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil import house_choice, paid
from basil.app import BasilApp
from basil.config import Settings
from basil.db import Database
from basil.hal.offline import CHOICE_KEY, MODE_KEY, chosen_mode
from basil.server import create_app
from tests.conftest import FakeAnthropic


@pytest.fixture
def outbound(monkeypatch):  # type: ignore[no-untyped-def]
    """Every HTTP request to anywhere but this machine."""
    seen: list[str] = []
    real = aiohttp.ClientSession._request

    async def spy(self, method, url, *a, **k):  # type: ignore[no-untyped-def]
        if not str(url).startswith(("/", "http://127.0.0.1", "http://localhost")):
            seen.append(str(url))
            raise aiohttp.ClientConnectionError("blocked by the test")
        return await real(self, method, url, *a, **k)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", spy)
    return seen


@pytest.fixture
def start(settings, clock):  # type: ignore[no-untyped-def]
    running: list = []

    async def go(**changes):  # type: ignore[no-untyped-def]
        settings.hardware_mode, settings.hardware_mode_defaulted = "simulator", True  # nothing in .env
        for key, value in changes.items():
            setattr(settings, key, value)
        basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
        await basil.start()
        web = TestClient(TestServer(create_app(basil)))
        await web.start_server()
        web.basil = basil  # type: ignore[attr-defined]
        running.append(web)
        return web

    yield go


async def stop(web) -> None:  # type: ignore[no-untyped-def]
    await web.close()
    await web.basil.stop()


async def post(web, body, path="/api/house-setup", status=200):  # type: ignore[no-untyped-def]
    resp = await web.post(path, json=body)
    assert resp.status == status, await resp.text()
    return await resp.json()


async def test_new_store_has_no_pretend_house_and_asks_once(start, outbound) -> None:  # type: ignore[no-untyped-def]
    web = await start()
    assert web.basil.hardware.mode == "off" and web.basil.db.get_setting(paid.KEY) == "off"
    first = await (await web.get("/api/house-setup")).json()
    assert (first["ask"], first["house"], first["devices"], first["restart_needed"], first["locked"]) == (
        True, "off", [], False, "")
    assert "options" not in first  # the screen asks about Home Assistant only
    skipped = await post(web, {"skip": True})
    assert (skipped["ask"], skipped["house"], skipped["restart_needed"]) == (False, "off", False)
    assert outbound == []
    await stop(web)
    web = await start()
    assert web.basil.hardware.mode == "off" and not (await (await web.get("/api/house-setup")).json())["ask"]
    await stop(web)


async def test_demo_house_after_a_restart_and_back(start, outbound) -> None:  # type: ignore[no-untyped-def]
    web = await start()
    said = await post(web, {"devices": [], "house": "demo"})
    assert (said["house"], said["restart_needed"]) == ("demo", True)
    await stop(web)
    web = await start()
    assert web.basil.hardware.mode == "simulator"
    changed = await post(web, {"house": "off"})  # later, from Settings
    assert (changed["house"], changed["restart_needed"], changed["devices"]) == ("off", True, [])
    await stop(web)
    web = await start()
    assert web.basil.hardware.mode == "off" and outbound == []
    await stop(web)


async def test_ticking_home_assistant_makes_no_request_until_yes(start, outbound, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    web = await start()
    monkeypatch.setattr(house_choice.discover, "cast_speakers", lambda: [])  # no multicast from a test
    saved = await post(web, {"devices": ["home_assistant", "alexa"], "house": "off"})
    assert saved["devices"] == ["home_assistant", "alexa"]
    for body in ({}, {"consent": False}, {"consent": "yes"}):
        await post(web, body, "/api/house-setup/find", 400)
    assert outbound == []
    assert (await post(web, {"consent": True}, "/api/house-setup/find"))["found"] is False
    assert outbound == ["http://homeassistant.local:8123/manifest.json"]  # one address, one request
    await stop(web)


@pytest.mark.parametrize("body", [{}, {"devices": ["toaster"]}, {"devices": "alexa"}, {"devices": [{}]},
                                  {"house": "live"}, {"devices": ["alexa"], "house": "on"}])
async def test_bad_answers_change_nothing(start, body) -> None:  # type: ignore[no-untyped-def]
    web = await start()
    await post(web, body, status=400)
    now = house_choice.read(web.basil)
    assert (now["ask"], now["devices"], now["house"]) == (True, [], "off")
    await stop(web)


async def test_an_install_with_data_is_not_asked_or_changed(start, settings) -> None:  # type: ignore[no-untyped-def]
    old = Database(settings.db_path)
    old.set_setting("user.name_asked", "1")
    old.close()
    web = await start()  # even with no HARDWARE_MODE line
    now = await (await web.get("/api/house-setup")).json()
    assert web.basil.hardware.mode == "simulator" and (now["ask"], now["house"]) == (False, "demo")
    await post(web, {"devices": ["cast"]})  # noting a device is not a house change
    assert house_choice.read(web.basil)["house"] == "demo"
    await stop(web)


async def test_hardware_mode_in_env_wins(start) -> None:  # type: ignore[no-untyped-def]
    web = await start(hardware_mode_defaulted=False)
    now = await (await web.get("/api/house-setup")).json()
    assert web.basil.hardware.mode == "simulator" and now["ask"] is False and "HARDWARE_MODE" in now["locked"]
    await post(web, {"house": "off"}, status=400)
    assert (await post(web, {"skip": True}))["house"] == "demo"
    await stop(web)


def test_mode_order(tmp_path) -> None:  # type: ignore[no-untyped-def]
    db = Database(tmp_path / "b.db")
    db.set_setting(CHOICE_KEY, "off")
    assert chosen_mode("simulator", db, True) == "off"
    assert chosen_mode("simulator", db, False) == "simulator"  # set in .env
    assert chosen_mode("live", db, False) == "live"
    db.set_setting(MODE_KEY, "off")  # an older switch keeps working as before
    assert chosen_mode("simulator", db, False) == "off"
    db.close()


def test_env_example_leaves_the_choice_open() -> None:
    from basil.config import load_dotenv

    env: dict[str, str] = {}
    load_dotenv(".env.example", env)
    assert "HARDWARE_MODE" not in env
    assert Settings.from_env(env, dotenv=None).hardware_mode_defaulted
    assert not Settings.from_env({"HARDWARE_MODE": "simulator"}, dotenv=None).hardware_mode_defaulted


async def test_doctor_reports_the_house_the_server_runs(start, settings) -> None:  # type: ignore[no-untyped-def]
    from basil.__main__ import house_mode

    settings.hardware_mode_defaulted = True
    assert house_mode(settings) == "off" and not settings.db_path.is_file()  # new: nothing created by asking
    web = await start()
    await post(web, {"house": "demo"})
    assert house_mode(settings) == "simulator"
    await stop(web)


async def test_older_answers_are_still_read_and_kept(start) -> None:  # type: ignore[no-untyped-def]
    web = await start()
    web.basil.db.set_setting(house_choice.DEVICES_KEY, '["camera", "cast", "alexa", "home_assistant"]')
    now = await (await web.get("/api/house-setup")).json()
    assert now["devices"] == ["home_assistant", "camera", "cast", "alexa"]
    assert (await post(web, {"devices": now["devices"][1:]}))["devices"] == ["camera", "cast", "alexa"]  # "Not yet"
    await stop(web)


@pytest.mark.parametrize("ha,speakers,line", [
    (False, [], house_choice.NOTHING_FOUND),
    (False, ["Kitchen speaker"], "Found Google Cast: Kitchen speaker. Speaking through them isn't in this download yet."),
    (True, [], f"Found Home Assistant at {house_choice.HA_ADDRESS}.")])
async def test_looking_for_devices_answers_in_one_line(monkeypatch, ha, speakers, line) -> None:  # type: ignore[no-untyped-def]
    async def home_assistant() -> bool:
        return ha

    monkeypatch.setattr(house_choice, "_home_assistant", home_assistant)
    monkeypatch.setattr(house_choice.discover, "cast_speakers", lambda: speakers)
    assert (await house_choice.find())["line"] == line
