"""D15-1: a JSON body of the wrong shape gets a 400 with a plain reason, never a 500.

A fake Claude client, a temporary data folder and a loopback test server (this PC, so no token is needed).
"""
from __future__ import annotations

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.server import create_app
from tests.conftest import FakeAnthropic

LIST_BODY_ROUTES = ["/api/bluetooth/radio", "/api/driving", "/api/health/recovery", "/api/mission-hours/trade",
                    "/api/spotify/control", "/api/spotify/setup", "/api/surround/levels", "/api/surround/timing"]


@pytest.fixture
async def served(settings, clock):  # type: ignore[no-untyped-def]
    settings.api_token = "test-token"
    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    yield basil, client
    await client.close()
    await basil.stop()


@pytest.mark.parametrize("path", LIST_BODY_ROUTES)
async def test_a_list_body_is_a_400_not_a_500(served, path: str) -> None:  # type: ignore[no-untyped-def]
    _, client = served
    reply = await client.post(path, json=[1])
    if reply.status == 404 and path == "/api/bluetooth/radio":
        pytest.skip("Bluetooth isn't set up in this test app")
    assert reply.status == 400, (path, reply.status, await reply.text())


@pytest.mark.parametrize("path, body", [
    ("/api/fresh-start", {"title": "Call the plumber", "minutes": {"x": 1}}),
    ("/api/tasks", {"title": {"x": 1}}),
    ("/api/surround/timing", {}),
    ("/api/surround/timing", {"delay_ms": {"x": 1}}),
])
async def test_a_field_of_the_wrong_type_is_a_400(served, path: str, body: dict) -> None:  # type: ignore[no-untyped-def]
    _, client = served
    reply = await client.post(path, json=body)
    assert reply.status == 400, (path, reply.status, await reply.text())


async def test_good_bodies_still_work(served) -> None:  # type: ignore[no-untyped-def]
    _, client = served
    assert (await client.post("/api/tasks", json={"title": "Call the plumber"})).status == 201
    assert (await client.post("/api/driving", json={"on": False})).status == 200
    assert (await client.post("/api/health/recovery", json={"tag": "sauna"})).status == 200
    assert (await client.post("/api/health/recovery", json={"tag": "steam"})).status == 400


async def test_trying_a_mind_that_cannot_answer_is_a_503(served) -> None:  # type: ignore[no-untyped-def]
    _, client = served
    reply = await client.post("/api/brain/try", json={"text": "hello", "engine": "local"})
    assert reply.status == 503, await reply.text()
    assert "error" in await reply.json()
