"""Tickets instead of the API token in URLs: short-lived, read-only, and the old ?token= only through a grace date."""
from __future__ import annotations

import pytest

from basil.tickets import MAX_LIVE, TicketBook


class Now:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def test_ticket_is_read_only_and_expires():
    now = Now()
    book = TicketBook(now)
    t = book.issue()
    assert t["expires_in"] == 600 and len(t["ticket"]) >= 30
    assert book.valid(t["ticket"], "GET") and book.valid(t["ticket"], "head")
    assert not book.valid(t["ticket"], "POST") and not book.valid(t["ticket"], "DELETE")  # single purpose
    assert not book.valid("made-up", "GET") and not book.valid("", "GET")
    now.t += 601
    assert not book.valid(t["ticket"], "GET")


def test_tickets_are_signed_not_stored_so_they_survive_a_restart():
    now = Now()
    first = TicketBook(now, secret="s3cret-token")
    t = first.issue()["ticket"]
    assert TicketBook(now, secret="s3cret-token").valid(t, "GET")  # Basil restarted: same token, empty memory
    assert not TicketBook(now, secret="another-token").valid(t, "GET")  # a new token voids old tickets
    stamp, nonce, sig = t.split(".")
    assert first.check(f"{int(stamp, 16) + 3600:x}.{nonce}.{sig}", "GET") == "bad"  # a later expiry needs a new MAC
    assert first.check(t, "POST") == "write" and first.check("made-up", "GET") == "bad"
    now.t += 601
    assert first.check(t, "GET") == "expired"
    for _ in range(MAX_LIVE + 20):
        first.issue()
    assert not hasattr(first, "_live")  # nothing kept per ticket: the book can't grow


async def test_middleware_ticket_grace_and_expiry(settings, fake_client, monkeypatch):
    from aiohttp.test_utils import TestClient, TestServer

    from basil import server
    from basil.app import BasilApp

    settings.api_token = "s3cret-token"
    app = BasilApp(settings, client=fake_client, background=False)
    client = TestClient(TestServer(server.create_app(app)))
    await client.start_server()
    remote = {"Host": "pc.tail1.ts.net"}
    try:
        assert (await client.post("/api/ws-ticket", headers=remote)).status == 401  # a ticket needs the token
        r = await client.post("/api/ws-ticket", headers={**remote, "X-Basil-Token": "s3cret-token"})
        ticket = (await r.json())["ticket"]
        assert (await client.get(f"/api/state?ticket={ticket}", headers=remote)).status == 200
        assert (await client.post(f"/api/notifications/seen?ticket={ticket}", headers=remote, json={})).status == 401
        assert (await client.get("/api/state?ticket=nope", headers=remote)).status == 401

        monkeypatch.setattr(server, "QUERY_TOKEN_UNTIL", "2999-01-01")  # inside the grace period
        assert (await client.get("/api/state?token=s3cret-token", headers=remote)).status == 200
        monkeypatch.setattr(server, "QUERY_TOKEN_UNTIL", "2000-01-01")  # after it: tickets only
        assert (await client.get("/api/state?token=s3cret-token", headers=remote)).status == 401
        assert (await client.get("/api/state", headers={**remote, "X-Basil-Token": "s3cret-token"})).status == 200

        app.tickets._now = lambda: 10**12  # far in the future: the ticket has expired
        assert (await client.get(f"/api/state?ticket={ticket}", headers=remote)).status == 401
    finally:
        await client.close()
        app.db.close()


async def test_only_a_socket_ticket_can_speak_on_the_websocket(settings, fake_client):
    """Security review, SR6: a ticket from a media link opened /ws and could chat and confirm as the user."""
    from aiohttp import WSServerHandshakeError
    from aiohttp.test_utils import TestClient, TestServer

    from basil import server
    from basil.app import BasilApp

    settings.api_token = "s3cret-token"
    app = BasilApp(settings, client=fake_client, background=False)
    said: list[str] = []

    async def chat(text: str, **_: object) -> dict[str, str]:
        said.append(text)
        return {"text": "ok"}

    app.chat = chat  # type: ignore[method-assign]
    client = TestClient(TestServer(server.create_app(app)))
    await client.start_server()
    remote = {"Host": "pc.tail1.ts.net"}
    keyed = {**remote, "X-Basil-Token": "s3cret-token"}

    async def ticket(**body: object) -> str:
        return (await (await client.post("/api/ws-ticket", headers=keyed, json=body)).json())["ticket"]

    async def answer(ws) -> dict:  # type: ignore[no-untyped-def]
        while True:
            data = await ws.receive_json(timeout=10)
            if data["type"] in ("reply", "error"):
                return data

    try:
        listen = await client.ws_connect(f"/ws?ticket={await ticket()}", headers=remote)
        await listen.send_json({"type": "chat", "text": "unlock it"})
        assert (await answer(listen))["type"] == "error" and said == []
        await listen.close()
        once = await ticket(socket=True)
        assert (await client.get(f"/api/state?ticket={once}", headers=remote)).status == 401  # /ws only
        speak = await client.ws_connect(f"/ws?ticket={once}", headers=remote)
        await speak.send_json({"type": "chat", "text": "hello"})
        assert (await answer(speak))["type"] == "reply" and said == ["hello"]
        await speak.close()
        with pytest.raises(WSServerHandshakeError):  # once
            await client.ws_connect(f"/ws?ticket={once}", headers=remote)
    finally:
        await client.close()
        app.db.close()


def test_grace_date():
    from basil.server import QUERY_TOKEN_UNTIL, query_token_allowed

    assert query_token_allowed("2026-11-27") and query_token_allowed(QUERY_TOKEN_UNTIL)
    assert not query_token_allowed("2027-01-16")
