"""Per-device keys (SECURITY.md T6): each device can swap the master token for its own revocable key."""
from __future__ import annotations

import json

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.devicekeys import KEY, MAX_DEVICES, PREFIX, DeviceKeys

PHONE = {"Host": "pc.tail1.ts.net", "X-Forwarded-For": "100.64.0.7"}
TABLET = {"Host": "pc.tail1.ts.net", "X-Forwarded-For": "100.64.0.8"}


def test_a_key_is_shown_once_and_kept_only_as_a_hash(db) -> None:  # type: ignore[no-untyped-def]
    now = [1000.0]
    keys = DeviceKeys(db, time_fn=lambda: now[0])
    phone = keys.mint("  Phone  (Chrome on Android) ")
    assert phone["key"].startswith(PREFIX) and phone["name"] == "Phone (Chrome on Android)"
    assert phone["key"] not in (db.get_setting(KEY) or "")  # only its hash is stored
    assert keys.check(phone["key"]) == phone["id"]
    assert keys.check("bdk_wrong") is None and keys.check("") is None and keys.check("the-master-token") is None
    now[0] += 600
    keys.check(phone["key"])
    assert keys.list()[0]["last_seen"] == 1600 and "hash" not in keys.list()[0]
    assert keys.revoke(phone["id"]) and keys.check(phone["key"]) is None and not keys.revoke(phone["id"])
    assert keys.list()[0]["revoked"] == 1600


def test_a_new_phones_first_use_shows_at_once(db) -> None:  # type: ignore[no-untyped-def]
    now = [1000.0]
    keys = DeviceKeys(db, time_fn=lambda: now[0])
    made = keys.mint("Phone")
    now[0] = 1002.0  # "Connect a phone" is on the screen, waiting to see it
    keys.check(made["key"])
    assert keys.list()[0]["last_seen"] == 1002
    now[0] = 1010.0
    keys.check(made["key"])
    assert keys.list()[0]["last_seen"] == 1002  # from then on at most every five minutes


def test_codes_nobody_scanned_never_block_a_new_phone(db) -> None:  # type: ignore[no-untyped-def]
    now = [1000.0]
    keys = DeviceKeys(db, time_fn=lambda: now[0])
    used = keys.mint("Phone")
    now[0] += 1
    assert keys.check(used["key"])
    made = []
    for _ in range(25):  # 0.2.3: "20 devices already have keys; revoke one first" on the 20th press
        now[0] += 1
        made.append(keys.mint("Phone"))
    assert keys.check(used["key"]) and keys.check(made[-1]["key"]) and keys.check(made[0]["key"]) is None
    assert len(keys.list()) == MAX_DEVICES
    for m in made[-(MAX_DEVICES - 1):]:
        now[0] += 1
        assert keys.check(m["key"])
    with pytest.raises(ValueError, match="revoke one first"):  # all in use: nobody is cut off
        keys.mint("Phone")


async def test_the_server_takes_device_keys_alongside_the_master_token(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.server import create_app

    settings.api_token = "s3cret-token"
    app = BasilApp(settings, client=fake_client, background=False)
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    try:
        master = {**PHONE, "X-Basil-Token": "s3cret-token"}
        # the phone swaps the master token for its own key
        mint = await client.post("/api/devices/self", json={"name": "Phone"}, headers=master)
        assert mint.status == 200
        phone_key = (await mint.json())["key"]
        own = {**PHONE, "X-Basil-Token": phone_key}
        assert (await client.get("/api/state", headers=own)).status == 200
        listing = await (await client.get("/api/devices", headers=own)).json()
        assert listing["me"].startswith("device:") and listing["devices"][0]["name"] == "Phone"
        assert "key" not in json.dumps(listing["devices"]) and "hash" not in json.dumps(listing["devices"])
        # a device key can't make more keys or revoke another device
        assert (await client.post("/api/devices/self", json={"name": "x"}, headers=own)).status == 403
        tablet_key = (await (await client.post("/api/devices/self", json={"name": "Tablet"},
                                               headers={**TABLET, "X-Basil-Token": "s3cret-token"})).json())["key"]
        tablet_id = app.device_keys.check(tablet_key)
        assert (await client.post(f"/api/devices/{tablet_id}/revoke", headers=own)).status == 403
        # the master token (or this PC) revokes; the lost tablet's key stops working, the phone's doesn't
        assert (await client.post(f"/api/devices/{tablet_id}/revoke", headers=master)).status == 200
        assert (await client.get("/api/state", headers={**TABLET, "X-Basil-Token": tablet_key})).status == 401
        assert (await client.get("/api/state", headers=own)).status == 200
        assert (await client.get("/api/state", headers=master)).status == 200  # the master token still works
        # a device can revoke itself
        phone_id = listing["me"].split(":", 1)[1]
        assert (await client.post(f"/api/devices/{phone_id}/revoke", headers=own)).status == 200
        assert (await client.get("/api/state", headers=own)).status == 401
    finally:
        await client.close()


async def test_revoking_cuts_off_what_the_device_already_holds(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    """Security review, SR7: an open socket, a ticket and a push subscription all outlived the revoked key."""
    from aiohttp import WSMsgType, WSServerHandshakeError

    from basil.app import BasilApp
    from basil.server import create_app

    settings.api_token = "s3cret-token"
    app = BasilApp(settings, client=fake_client, background=False)
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    master = {**PHONE, "X-Basil-Token": "s3cret-token"}
    try:
        key = (await (await client.post("/api/devices/self", json={"name": "Tablet"}, headers=master)).json())["key"]
        dev = app.device_keys.check(key)
        own = {**PHONE, "X-Basil-Token": key}

        async def ticket(**body: object) -> str:
            return (await (await client.post("/api/ws-ticket", headers=own, json=body)).json())["ticket"]

        link, once = await ticket(), await ticket(socket=True)
        ws = await client.ws_connect(f"/ws?ticket={await ticket(socket=True)}", headers=PHONE)
        await ws.receive_json(timeout=10)  # hello
        sub = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "a", "auth": "b"}}
        assert (await client.post("/api/push/subscribe", json={"subscription": sub}, headers=own)).status == 200
        assert (await client.get(f"/api/cameras/thumbs/no.jpg?ticket={link}", headers=PHONE)).status == 404  # let in

        assert (await client.post(f"/api/devices/{dev}/revoke", headers=master)).status == 200
        closed = await ws.receive(timeout=10)
        while closed.type == WSMsgType.TEXT:
            closed = await ws.receive(timeout=10)
        assert closed.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING, WSMsgType.ERROR)
        assert app.push.subscriptions() == []
        assert (await client.get(f"/api/cameras/thumbs/no.jpg?ticket={link}", headers=PHONE)).status == 401
        with pytest.raises(WSServerHandshakeError):
            await client.ws_connect(f"/ws?ticket={once}", headers=PHONE)
    finally:
        await client.close()
        app.db.close()


async def test_a_broken_key_store_never_locks_out_the_master_token(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.server import create_app

    settings.api_token = "s3cret-token"
    app = BasilApp(settings, client=fake_client, background=False)

    class Broken:
        def check(self, key: str) -> str | None:
            raise RuntimeError("database is locked")

    app.device_keys = Broken()  # type: ignore[assignment]
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    try:
        assert (await client.get("/api/state", headers={**PHONE, "X-Basil-Token": "s3cret-token"})).status == 200
        assert (await client.get("/api/state", headers={**PHONE, "X-Basil-Token": "bdk_anything"})).status == 401
    finally:
        await client.close()
