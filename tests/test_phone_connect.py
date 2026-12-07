""""Connect a phone": every state the button can land in, with Tailscale faked (nothing real runs)."""
from __future__ import annotations

import json

import pytest

from basil import phone

LOCAL = {"Host": "127.0.0.1:8765"}
RUNNING = {"BackendState": "Running", "Self": {"DNSName": "pc.tail1.ts.net."}, "CertDomains": ["pc.tail1.ts.net"]}


def fake_tailscale(monkeypatch, status: dict | None, serve: tuple[int, str] = (0, ""), installed: bool = True):
    calls: list[tuple[str, ...]] = []

    async def run(*args: str, timeout: float = 6.0) -> tuple[int, str]:
        calls.append(args)
        if args[:1] == ("status",):
            return (0, json.dumps(status)) if status is not None else (1, "failed to connect to local tailscaled")
        return serve

    monkeypatch.setattr(phone, "find_tailscale", lambda: r"C:\fake\tailscale.exe" if installed else None)
    monkeypatch.setattr(phone, "_run", run)
    return calls


@pytest.fixture
async def client(settings, fake_client):
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app

    settings.api_token = ""
    app = BasilApp(settings, client=fake_client, background=False)
    c = TestClient(TestServer(create_app(app)))
    await c.start_server()
    c.basil = app  # type: ignore[attr-defined]
    try:
        yield c
    finally:
        await c.close()
        app.db.close()


async def press(client) -> dict:
    resp = await client.post("/api/phone/connect", headers=LOCAL)
    assert resp.status == 200
    return await resp.json()


async def test_no_tailscale_says_install(client, monkeypatch):
    fake_tailscale(monkeypatch, None, installed=False)
    out = await press(client)
    assert out == {"state": "install", "link": "https://tailscale.com/download"}


async def test_signed_out_says_sign_in(client, monkeypatch):
    fake_tailscale(monkeypatch, {"BackendState": "NeedsLogin"})
    assert (await press(client))["state"] == "signin"
    fake_tailscale(monkeypatch, None)  # the service isn't running at all
    assert (await press(client))["state"] == "signin"


async def test_https_off_says_how_and_never_runs_serve(client, monkeypatch):
    calls = fake_tailscale(monkeypatch, {**RUNNING, "CertDomains": None})
    out = await press(client)
    assert out["state"] == "https" and out["link"] == "https://login.tailscale.com/admin/dns"
    assert "HTTPS Certificates" in out["step"]
    assert not any(c[0] == "serve" for c in calls)
    fake_tailscale(monkeypatch, RUNNING, serve=(1, "error: HTTPS cert support is not enabled for your tailnet"))
    assert (await press(client))["state"] == "https"
    fake_tailscale(monkeypatch, RUNNING, serve=(124, "timed out"))  # serve waiting for HTTPS to be turned on
    assert (await press(client))["state"] == "https"


async def test_success_gives_a_new_revocable_key_per_phone(client, monkeypatch):
    calls = fake_tailscale(monkeypatch, RUNNING)
    first = await press(client)
    assert first["state"] == "ready" and first["https_url"] == "https://pc.tail1.ts.net"
    assert first["phone_url"].startswith("https://pc.tail1.ts.net/?token=bdk_")
    assert first["qr"].lstrip().startswith("<?xml")
    assert ("serve", "--bg", "8765") in calls and not any("funnel" in c for c in calls)
    key = first["phone_url"].split("token=", 1)[1]
    ts = {"Host": "pc.tail1.ts.net", "X-Forwarded-For": "100.64.0.2"}
    assert (await client.get("/api/state", headers={**ts, "X-Basil-Token": key})).status == 200
    second = await press(client)
    assert second["device"] != first["device"]  # one key per phone
    assert (await client.post(f"/api/devices/{first['device']}/revoke", headers=LOCAL)).status == 200
    assert (await client.get("/api/state", headers={**ts, "X-Basil-Token": key})).status == 401


async def test_token_made_once_and_reused(client, monkeypatch):
    fake_tailscale(monkeypatch, None, installed=False)
    basil = client.basil
    assert basil.settings.api_token == ""
    await press(client)
    token = basil.settings.api_token
    assert len(token) >= 40 and phone.saved_token(basil.db) == token
    if phone.vault.available():
        assert token not in (basil.db.get_setting(phone.SAVED_SETTING) or "")  # sealed at rest (Windows DPAPI)
    await press(client)
    assert basil.settings.api_token == token
    # the PC's own browser still needs nothing; another device now needs the token
    assert (await client.get("/api/state", headers=LOCAL)).status == 200
    ts = {"Host": "pc.tail1.ts.net", "X-Forwarded-For": "100.64.0.2"}
    assert (await client.get("/api/state", headers=ts)).status == 401
    assert (await client.get("/api/state", headers={**ts, "X-Basil-Token": token})).status == 200


def test_saved_token_is_laid_over_an_empty_env_at_startup(settings, fake_client):
    from basil.app import BasilApp

    settings.api_token = ""
    first = BasilApp(settings, client=fake_client, background=False)
    phone.ensure_token(first)
    token = first.settings.api_token
    first.db.close()
    settings.api_token = ""
    again = BasilApp(settings, client=fake_client, background=False)
    try:
        assert again.settings.api_token == token
    finally:
        again.db.close()


async def test_another_device_cannot_press_it(client, monkeypatch):
    calls = fake_tailscale(monkeypatch, RUNNING)
    ts = {"Host": "pc.tail1.ts.net", "X-Forwarded-For": "100.64.0.2"}
    assert (await client.post("/api/phone/connect", headers=ts)).status == 403  # no token yet: refused outright
    phone.ensure_token(client.basil)
    token = client.basil.settings.api_token
    assert (await client.post("/api/phone/connect", headers={**ts, "X-Basil-Token": token})).status == 403
    cross = {**LOCAL, "Origin": "https://evil.example", "X-Basil-Token": token}
    assert (await client.post("/api/phone/connect", headers=cross)).status == 403
    assert calls == []
