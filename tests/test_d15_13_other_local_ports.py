"""D15-13: a page from another port on this PC (another app, a dev server) can't open Basil's event socket or post
to its API. Basil's own page and the HUD's dev server still can."""
from __future__ import annotations

import pytest
from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.server import create_app
from tests.conftest import FakeAnthropic


@pytest.fixture
async def client(settings, clock):  # type: ignore[no-untyped-def]
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    c = TestClient(TestServer(create_app(basil)))
    await c.start_server()
    yield c
    await c.close()
    await basil.stop()


@pytest.mark.parametrize("origin", ["http://localhost:3000", "http://127.0.0.1:8888", "http://[::1]:9999"])
async def test_another_local_port_is_another_site(client, origin: str) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(WSServerHandshakeError) as refused:
        await client.ws_connect("/ws", headers={"Origin": origin})
    assert refused.value.status == 403
    r = await client.post("/api/chat", json={"text": "hello"}, headers={"Origin": origin})
    assert r.status == 403


async def test_basils_own_page_still_connects(client) -> None:  # type: ignore[no-untyped-def]
    for origin in (f"http://127.0.0.1:{client.port}", f"http://localhost:{client.port}", "http://localhost:5173"):
        ws = await client.ws_connect("/ws", headers={"Origin": origin})
        await ws.close()


def test_the_port_rule() -> None:
    from basil.server import local_origin

    assert local_origin("http://localhost:8765", "localhost:8765")
    assert local_origin("http://127.0.0.1:8765", "localhost:8765")
    assert local_origin("http://localhost", "localhost")
    assert local_origin("http://localhost:5173", "127.0.0.1:8765")
    assert not local_origin("http://localhost:3000", "127.0.0.1:8765")
    assert not local_origin("https://localhost", "localhost:8765")
    assert not local_origin("http://evil.example:8765", "evil.example:8765")


TAILSCALE = {"Host": "pc.tail1.ts.net", "Origin": "https://pc.tail1.ts.net", "X-Forwarded-For": "100.64.0.7",
             "X-Forwarded-Host": "pc.tail1.ts.net", "Sec-Fetch-Site": "same-origin"}


async def _opens(client, **headers: str) -> bool:  # type: ignore[no-untyped-def]
    try:
        ws = await client.ws_connect("/ws", headers=headers)
    except WSServerHandshakeError:
        return False
    await ws.close()
    return True


@pytest.mark.parametrize("token", ["", "s3cret-token"])
async def test_the_phone_over_tailscale_and_the_hud_still_work(client, token: str) -> None:  # type: ignore[no-untyped-def]
    """Basil's page as Tailscale serves it (the phone and the tablet) signs in with its token as before; the HUD on
    Basil's own port needs none; another local port counts as any other website."""
    for key, value in client.app.items():
        if isinstance(value, BasilApp):
            value.settings.api_token = token
    key = {"X-Basil-Token": token} if token else {}
    if token:
        assert await _opens(client, **TAILSCALE, **key)
        r = await client.post("/api/tasks", json={"title": "from the phone"}, headers={**TAILSCALE, **key})
        assert r.status == 201
    # with no token set, a page from another machine is refused, as before this change
    assert not await _opens(client, **TAILSCALE)
    for host in ("127.0.0.1:8765", "localhost:8765"):
        hud = {"Host": host, "Origin": f"http://{host}", "Sec-Fetch-Site": "same-origin"}
        assert await _opens(client, **hud)
        assert (await client.post("/api/tasks", json={"title": "from the HUD"}, headers=hud)).status == 201
        other = {"Host": host, "Origin": "http://localhost:3000", "Sec-Fetch-Site": "same-site"}
        assert not await _opens(client, **other)
        assert (await client.post("/api/tasks", json={"title": "x"}, headers=other)).status in (401, 403)
    # a program on this PC (a script, Home Assistant) sends no Origin at all
    assert (await client.post("/api/tasks", json={"title": "script"}, headers={"Host": "127.0.0.1:8765"})).status == 201


def test_another_port_can_be_allowed(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from basil.server import local_origin

    monkeypatch.setenv("BASIL_DEV_ORIGIN_PORTS", "3000, 4173")
    assert local_origin("http://localhost:4173", "127.0.0.1:8765") and not local_origin("http://localhost:9", "127.0.0.1:8765")
