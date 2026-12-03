"""Z-Wave stick firmware row on Going live, from mocked Home Assistant replies."""
from __future__ import annotations

from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from basil import zwavestick

ENTRIES = [{"domain": "zwave_js", "state": "loaded", "entry_id": "abc"}]


def test_assess_judges_only_what_the_version_says() -> None:
    assert zwavestick.assess("7.23.1") == ("warn", "7.23.1, older than 7.23.2")
    assert zwavestick.assess("7.22") == ("warn", "7.22, older than 7.23.2")
    assert zwavestick.assess("7.23.2") == ("done", "7.23.2")
    assert zwavestick.assess("7.24") == ("done", "7.24")
    for unclear in ("7.23", "1.40", "", None, "unknown"):
        assert zwavestick.assess(unclear) is None


def _ha(result: dict[str, Any] | None, seen: list[dict[str, Any]]) -> web.Application:
    async def socket(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "auth_required"})
        await ws.receive_json()
        await ws.send_json({"type": "auth_ok"})
        msg = await ws.receive_json()
        seen.append(msg)
        await ws.send_json({"id": msg["id"], "type": "result", "success": result is not None, "result": result})
        await ws.close()
        return ws

    app = web.Application()
    app.router.add_get("/api/websocket", socket)
    return app


@pytest.mark.asyncio
async def test_reads_the_controller_firmware_with_one_read_only_command() -> None:
    seen: list[dict[str, Any]] = []
    async with TestServer(_ha({"controller": {"firmware_version": "7.23.1", "sdk_version": "7.23.1"}}, seen)) as ha:
        got = await zwavestick.firmware(str(ha.make_url("/")), "test-token", ENTRIES)
    assert got == ("warn", "7.23.1, older than 7.23.2")
    assert seen == [{"id": 1, "type": "zwave_js/network_status", "entry_id": "abc"}]


@pytest.mark.asyncio
async def test_silent_when_unreadable_or_not_set_up() -> None:
    async with TestServer(_ha(None, [])) as ha:  # Home Assistant refuses the command
        assert await zwavestick.firmware(str(ha.make_url("/")), "test-token", ENTRIES) is None
    assert await zwavestick.firmware("http://127.0.0.1:9", "test-token", []) is None
    not_loaded = [{"domain": "zwave_js", "state": "setup_retry", "entry_id": "abc"}]
    assert await zwavestick.firmware("http://127.0.0.1:9", "test-token", not_loaded) is None


@pytest.mark.asyncio
async def test_the_row_follows_the_zwave_step_on_going_live(settings, monkeypatch) -> None:
    from dataclasses import replace
    from types import SimpleNamespace

    from basil import setup

    async def states(url: str, token: str) -> list[dict[str, Any]]:
        return []

    async def entries(url: str, token: str) -> list[dict[str, Any]]:
        return ENTRIES

    async def areas(url: str, token: str) -> list[list[Any]]:
        return []

    async def old(url: str, token: str, got: list[dict[str, Any]]) -> tuple[str, str]:
        return "warn", "7.23.1, older than 7.23.2"

    monkeypatch.setattr(setup, "ha_states", states)
    monkeypatch.setattr(setup, "ha_entries", entries)
    monkeypatch.setattr(setup, "ha_areas", areas)
    monkeypatch.setattr(zwavestick, "firmware", old)
    app = SimpleNamespace(settings=replace(settings, ha_url="http://ha.invalid", ha_token="test-token"))
    ids = [s["id"] for s in (await setup.checklist(app))["steps"]]
    assert ids[ids.index("day1_zwave") + 1] == "zwave_firmware"
