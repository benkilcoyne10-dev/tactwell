"""Pins the gaps closed by the threat model (SECURITY.md) and the doors it lists as deliberately open."""
from __future__ import annotations

from pathlib import Path

import aiohttp
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request

from basil.server import tokenless_refusal

ROOT = Path(__file__).resolve().parents[1]


def _req(headers: dict[str, str], method: str = "GET", path: str = "/api/state", remote: str = "127.0.0.1"):
    """A request from ``remote`` (this PC unless said otherwise: tokenless Tactwell refuses any other caller)."""
    from unittest import mock

    transport = mock.Mock()
    transport.get_extra_info.side_effect = lambda name, default=None: (remote, 50123) if name == "peername" \
        else default
    return make_mocked_request(method, path, headers=headers, transport=transport)


def test_tokenless_refuses_dns_rebinding_and_cross_site():
    assert tokenless_refusal(_req({"Host": "127.0.0.1:8765"})) is None
    assert tokenless_refusal(_req({"Host": "localhost:8765", "Origin": "http://localhost:8765"})) is None
    assert tokenless_refusal(_req({"Host": "[::1]:8765"})) is None
    # over Tailscale serve it is another device: refused until a token is set
    assert "BASIL_API_TOKEN" in tokenless_refusal(_req({"Host": "pc.tail1.ts.net", "Origin": "https://pc.tail1.ts.net"}))
    # DNS rebinding: the page is "same origin" but the Host gives it away
    assert "rebinding" in tokenless_refusal(_req({"Host": "evil.example:8765", "Origin": "http://evil.example:8765"}))
    # plain CSRF from another site
    assert "another website" in tokenless_refusal(_req({"Host": "127.0.0.1:8765", "Origin": "https://evil.example"},
                                                       "POST", "/api/chat"))
    assert "another website" in tokenless_refusal(_req({"Host": "127.0.0.1:8765", "Origin": "null"}, "POST"))
    assert tokenless_refusal(_req({"Host": "127.0.0.1:8765", "Sec-Fetch-Site": "cross-site"})) is not None
    # a look-alike Tailscale name that is another site's origin is still cross-site
    assert tokenless_refusal(_req({"Host": "pc.tail1.ts.net", "Origin": "https://evil.ts.net"}, "POST")) is not None


async def test_tokenless_server_blocks_web_pages_but_serves_this_pc(settings, fake_client):
    from basil.app import BasilApp
    from basil.server import create_app

    settings.api_token = ""
    app = BasilApp(settings, client=fake_client, background=False)
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    try:
        assert (await client.get("/api/state", headers={"Host": "127.0.0.1:8765"})).status == 200
        forged = await client.post("/api/chat", data='{"text": "unlock the front door"}',
                                   headers={"Host": "127.0.0.1:8765", "Origin": "https://evil.example",
                                            "Content-Type": "text/plain"})
        assert forged.status == 403
        rebound = await client.get("/api/state", headers={"Host": "evil.example:8765"})
        assert rebound.status == 403
        try:
            await client.ws_connect("/ws", headers={"Host": "127.0.0.1:8765", "Origin": "https://evil.example"})
            raise AssertionError("a cross-site WebSocket was let in without a token")
        except aiohttp.WSServerHandshakeError as exc:
            assert exc.status == 403
        # the HUD shell itself is not under /api, so it still loads
        assert (await client.get("/", headers={"Host": "127.0.0.1:8765"})).status == 200
        assert [k[1] for k in app.knocks.since(0)][-3:] == ["a web page"] * 3
    finally:
        await client.close()
        app.db.close()


async def test_doors_outside_the_token_stay_harmless(settings, fake_client, tmp_path):
    """The only routes that skip the token: /api/ping, one-time push actions, /share-target (a redirect),
    /media/<name> (TTS clips with random names, for Cast), the APK and the HUD's static files."""
    from basil.app import BasilApp
    from basil.server import create_app

    settings.api_token = "s3cret-token"
    app = BasilApp(settings, client=fake_client, background=False)
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    remote = {"Host": "pc.tail1.ts.net", "X-Forwarded-For": "100.64.0.9"}
    try:
        assert (await client.get("/api/ping", headers=remote)).status == 200
        assert (await client.post("/api/push/act/not-a-real-token", headers=remote)).status != 401
        assert (await client.get("/api/push/act/x", headers=remote)).status in (401, 405)  # POST only
        assert (await client.post("/api/push/act/a/b", headers=remote)).status in (401, 404)
        # media never walks out of its folder
        for name in ("..%2F.env", "..%5C.env", "%2E%2E%2Fbasil.db"):
            assert (await client.get(f"/media/{name}", headers=remote)).status == 404
        share = await client.post("/share-target", data={"text": "hi"}, headers=remote, allow_redirects=False)
        assert share.status == 303
        # every other API route still needs the token from the network
        for path in ("/api/state", "/api/tools", "/api/reminders"):
            assert (await client.get(path, headers=remote)).status == 401
        # a ticket never opens a write
        from basil.server import _tickets

        app_ticket = _tickets(client.server.app).issue()["ticket"]
        ticket = await client.post(f"/api/chat?ticket={app_ticket}", json={"text": "x"}, headers=remote)
        assert ticket.status == 401
    finally:
        await client.close()
        app.db.close()


def test_tts_media_names_are_unguessable():
    src = (ROOT / "basil" / "hal" / "cast.py").read_text(encoding="utf-8")
    assert "uuid.uuid4().hex" in src  # /media has no token (Cast can't send one), so names must be random


def test_security_md_covers_every_entry_point():
    doc = (ROOT / "SECURITY.md").read_text(encoding="utf-8").lower()
    for door in ("/api/ping", "/api/push/act", "/share-target", "/media", "ticket", "x-basil-token",
                 "tailscale", "mcp", "skills", "staff", "email", "calendar", "web page", "station",
                 "dns rebinding", "unlock"):
        assert door in doc, f"SECURITY.md doesn't cover {door}"
