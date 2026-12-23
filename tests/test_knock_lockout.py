"""Knock lockout: 10 wrong tokens in a minute from one device -> 429 for 15 minutes; tickets and push actions
still work, other devices are unaffected, and Garlic reports it."""
from __future__ import annotations

from aiohttp.test_utils import TestClient, TestServer

from basil.cos.securitywatch import Knocks, check_knocks


def test_the_counter() -> None:
    k = Knocks()
    for i in range(9):
        assert k.fail("a", now=1000 + i) is False
    assert k.locked_for("a", now=1009) == 0
    assert k.fail("a", now=1009) is True  # the tenth inside a minute
    assert 899 <= k.locked_for("a", now=1010) <= 900 and k.locked_for("b", now=1010) == 0
    assert k.locked_for("a", now=1009 + 15 * 60 + 1) == 0  # it ends by itself
    # spread out, it never locks: an old bookmark knocking now and then
    k2 = Knocks()
    assert not any(k2.fail("slow", now=t * 10.0) for t in range(30))


def test_sources_never_grow_without_bound() -> None:
    k = Knocks()
    for i in range(Knocks.MAX_SOURCES + 50):
        k.fail(f"s{i}", now=float(i))
    assert len(k._fails) <= Knocks.MAX_SOURCES


def test_garlic_reports_lockouts() -> None:
    k = Knocks()
    for i in range(10):
        k.add("tailscale", "/api/state", now=5000 + i)
        k.fail("x", now=5000 + i)
    out = check_knocks(k, 5100)
    assert out["status"] == "warn" and out["key"] == "knocks:lockout" and "1 lockout" in out["detail"]
    assert check_knocks(Knocks(), 5100)["status"] == "ok"


async def test_the_server_locks_one_device_out(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.server import _tickets, create_app

    settings.api_token = "s3cret-token"
    app = BasilApp(settings, client=fake_client, background=False)
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    phone = {"Host": "pc.tail1.ts.net", "X-Forwarded-For": "100.64.0.7"}
    tablet = {"Host": "pc.tail1.ts.net", "X-Forwarded-For": "100.64.0.8"}
    try:
        ticket = _tickets(client.server.app).issue()["ticket"]  # minted before the lockout
        for _ in range(10):
            assert (await client.get("/api/state", headers={**phone, "X-Basil-Token": "guess"})).status == 401
        locked = await client.get("/api/state", headers={**phone, "X-Basil-Token": "s3cret-token"})
        assert locked.status == 429 and int(locked.headers["Retry-After"]) > 800  # even the right token waits
        assert (await client.get("/api/state", headers={**tablet, "X-Basil-Token": "s3cret-token"})).status == 200
        assert (await client.get(f"/api/cameras/thumbs/no.jpg?ticket={ticket}", headers=phone)).status == 404  # tickets unaffected
        assert (await client.post("/api/push/act/expired", headers=phone)).status != 429  # push actions too
        assert (await client.get("/api/ping", headers=phone)).status == 200
        assert (await client.get("/api/state", headers={"Host": "127.0.0.1:8765"})).status == 200  # this PC
        assert len(app.knocks.lockouts_since(0)) == 1
    finally:
        await client.close()
        app.db.close()


async def test_old_tickets_and_a_device_key_in_a_link_never_lock_a_device_out(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    """Basil restarted, the tablet's open HUDs kept using their tickets (and built links with the
    station's own key before the first ticket came), and the tablet was locked out, "Hey Basil" included.
    Those are refused, not counted; a real wrong token still counts."""
    from basil.app import BasilApp
    from basil.server import create_app

    settings.api_token = "s3cret-token"
    app = BasilApp(settings, client=fake_client, background=False)
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    tablet = {"Host": "pc.tail1.ts.net", "X-Forwarded-For": "100.64.0.8"}
    try:
        key = app.device_keys.mint("Tablet station")["key"]
        for i in range(12):
            assert (await client.get(f"/api/state?ticket=old-{i}", headers=tablet)).status == 401
            assert (await client.get(f"/api/state?token={key}", headers=tablet)).status == 401  # never in a URL
        assert (await client.get("/api/state", headers={**tablet, "X-Basil-Token": key})).status == 200
        assert not app.knocks.lockouts_since(0) and not app.knocks.since(0)  # nothing counted, nothing reported
        for _ in range(10):
            assert (await client.get("/api/state", headers={**tablet, "X-Basil-Token": "guess"})).status == 401
        assert (await client.get("/api/state", headers={**tablet, "X-Basil-Token": "guess"})).status == 429
        # 0.1.4: a device's own key is too long to guess, so a lockout doesn't stop it (devices behind one Docker or
        # proxy address share a lockout); a short master token still waits (test_the_server_locks_one_device_out)
        assert (await client.get("/api/state", headers={**tablet, "X-Basil-Token": key})).status == 200
    finally:
        await client.close()
        app.db.close()



async def _server(settings, fake_client):  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from basil.server import create_app

    settings.api_token = "s3cret-token"
    app = BasilApp(settings, client=fake_client, background=False)
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    return app, client


# A proxy on this PC that adds to X-Forwarded-For (nginx's usual setting, a hosting proxy) keeps whatever the client
# sent in front of the address it saw itself. The lockout must count the proxy's own entry, the last one.
TS = {"Host": "pc.tail1.ts.net"}


async def test_a_made_up_forwarded_address_never_dodges_the_lockout(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    """The guesser at 100.64.0.9 says it is someone new on every try: it is locked out all the same."""
    app, client = await _server(settings, fake_client)
    try:
        for i in range(10):
            wrong = {**TS, "X-Forwarded-For": f"10.0.0.{i}, 100.64.0.9", "X-Basil-Token": "guess"}
            assert (await client.get("/api/state", headers=wrong)).status == 401
        again = {**TS, "X-Forwarded-For": "10.0.0.99, 100.64.0.9", "X-Basil-Token": "s3cret-token"}
        assert (await client.get("/api/state", headers=again)).status == 429
    finally:
        await client.close()
        app.db.close()


async def test_a_made_up_forwarded_address_never_locks_out_someone_else(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    """The guesser names the owner's phone (100.64.0.7) in front of its own address: only the guesser is locked out."""
    app, client = await _server(settings, fake_client)
    try:
        for _ in range(10):
            wrong = {**TS, "X-Forwarded-For": "100.64.0.7, 100.64.0.9", "X-Basil-Token": "guess"}
            assert (await client.get("/api/state", headers=wrong)).status == 401
        phone = {**TS, "X-Forwarded-For": "100.64.0.7", "X-Basil-Token": "s3cret-token"}
        assert (await client.get("/api/state", headers=phone)).status == 200
        guesser = {**TS, "X-Forwarded-For": "100.64.0.9", "X-Basil-Token": "s3cret-token"}
        assert (await client.get("/api/state", headers=guesser)).status == 429
    finally:
        await client.close()
        app.db.close()


def test_a_proxy_that_adds_its_own_header_line_is_still_the_one_counted() -> None:
    from aiohttp.test_utils import make_mocked_request
    from multidict import CIMultiDict

    from basil.server import knock_source

    def source(*lines: str) -> str:
        headers = CIMultiDict([("X-Forwarded-For", v) for v in lines])
        return knock_source(make_mocked_request("GET", "/api/state", headers=headers).clone(remote="127.0.0.1"))

    assert source("1.2.3.4", "100.64.0.7") == source("100.64.0.7") != source("1.2.3.4")
