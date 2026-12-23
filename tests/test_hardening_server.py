"""Hardening, Dec 22: the web server seen from outside, against the real app and every route it has."""
from __future__ import annotations

import asyncio
import re

import pytest
from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

from basil import server
from basil.app import BasilApp
from basil.doors import route_paths, skips_token

TOKEN = "s3cret-token-for-tests-0123456789-Zq"
AWAY = {"Host": "pc.tail1.ts.net", "X-Forwarded-For": "100.9.9.9"}


@pytest.fixture
async def away(settings, fake_client):  # type: ignore[no-untyped-def]
    settings.api_token = TOKEN
    app = BasilApp(settings, client=fake_client, background=False)
    client = TestClient(TestServer(server.create_app(app)))
    await client.start_server()
    client.basil = app  # type: ignore[attr-defined]
    yield client
    await client.close()
    app.db.close()


async def _status(port: int, line: str, **headers: str) -> int:
    """The path exactly as written: a client library would tidy it first."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    head = "".join(f"{k.replace('_', '-')}: {v}\r\n" for k, v in {**AWAY, "Connection": "close", **headers}.items())
    writer.write(f"{line} HTTP/1.1\r\n{head}\r\n".encode())
    await writer.drain()
    first = await asyncio.wait_for(reader.readline(), 20)
    writer.close()
    return int(first.split()[1])


async def test_no_spelling_of_any_route_gets_past_the_token(away) -> None:  # type: ignore[no-untyped-def]
    away.basil.knocks.locked_for = lambda source: 0  # every try answered on its own merits
    through = []
    for method, path in route_paths(away.server.app):
        if skips_token(method, path):
            continue
        path = re.sub(r"\{[^}]*\}", "1", path)
        for spelled in (path, "/" + path, "/." + path, "/x/.." + path, path.replace("/api", "/%61pi", 1), path + "/",
                        path.replace("/api/", "/api%2F", 1), "http://127.0.0.1" + path):
            status = await _status(away.port, f"{'GET' if method == '*' else method} {spelled}")
            if status not in (400, 401, 403, 404, 405):
                through.append((method, spelled, status))
    assert not through


async def test_a_made_up_key_in_any_alphabet_is_refused_and_counted(away) -> None:  # type: ignore[no-untyped-def]
    """compare_digest raises on letters outside ASCII: each try was a 500 with a traceback, and no lockout ever came."""
    assert await _status(away.port, "GET /api/state?ticket=ffffffffff.a.%C3%A9") == 401
    assert await _status(away.port, "GET /api/state?token=%C3%A9") == 401
    tries = [await _status(away.port, "GET /api/state", X_Basil_Token="pässwörd") for _ in range(12)]
    assert set(tries) == {401, 429} and tries[-1] == 429


async def test_a_leaked_picture_link_opens_pictures_only(away) -> None:  # type: ignore[no-untyped-def]
    """A link's ticket opened every read: memories, health, mail, and the live chat, for ten minutes."""
    keyed = {**AWAY, "X-Basil-Token": TOKEN}
    ticket = (await (await away.post("/api/ws-ticket", headers=keyed, json={})).json())["ticket"]
    cam = (await (await away.get("/api/cameras", headers=keyed)).json())[0]["id"]
    assert (await away.get(f"/api/cameras/{cam}/frame.jpg?ticket={ticket}", headers=AWAY)).status == 200
    opened = []
    for method, path in route_paths(away.server.app):
        path = re.sub(r"\{[^}]*\}", "1", path)
        if method in ("GET", "*") and not skips_token("GET", path) and not server.TICKET_PATHS.fullmatch(path) and path != "/ws":
            if (await away.get(f"{path}?ticket={ticket}", headers=AWAY)).status != 401:
                opened.append(path)
    assert not opened
    with pytest.raises(WSServerHandshakeError):
        await away.ws_connect(f"/ws?ticket={ticket}", headers=AWAY)
