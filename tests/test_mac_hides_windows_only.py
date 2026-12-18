"""On a Mac the HUD hides Windows-only cards: the server says which ones (PC control, Bluetooth) are unsupported."""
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


@pytest.mark.parametrize("platform", ["darwin", "win32"])
async def test_pc_control_and_bluetooth_say_if_this_computer_has_them(served, monkeypatch, platform) -> None:  # type: ignore[no-untyped-def]
    basil, client = served
    monkeypatch.setattr("basil.server.sys.platform", platform)
    basil.bluetooth.platform = platform
    on_windows = platform == "win32"
    assert (await (await client.get("/api/pc")).json())["supported"] is on_windows
    if not on_windows:  # a scan on Windows would run PowerShell; the Mac answer must not try
        assert (await (await client.get("/api/bluetooth")).json())["available"] is False
