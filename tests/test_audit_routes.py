"""Audit of Nov 29, test gap 5 (research/audit-2026-11-29.md): /api/lifegraph and /api/outbound over HTTP.

A fake Claude client, a temporary data folder and a loopback test server.
"""
from __future__ import annotations

import pytest
from aiohttp.test_utils import TestClient, TestServer

from basil.app import BasilApp
from basil.server import create_app
from tests.conftest import FakeAnthropic

AWAY = {"X-Forwarded-For": "100.64.0.9"}  # came through a proxy, so it isn't this PC and needs the token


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


@pytest.mark.parametrize("path", ["/api/lifegraph", "/api/lifegraph?q=anyone", "/api/outbound"])
async def test_away_from_this_pc_they_need_the_token(served, path: str) -> None:  # type: ignore[no-untyped-def]
    _, client = served
    assert (await client.get(path, headers=AWAY)).status == 401
    assert (await client.get(path, headers=AWAY | {"X-Basil-Token": "test-token"})).status == 200


async def test_lifegraph_gives_the_overview_then_one_connected_view(served) -> None:  # type: ignore[no-untyped-def]
    basil, client = served
    overview = await (await client.get("/api/lifegraph")).json()
    assert {"nodes", "links", "kinds", "starts"} <= set(overview)
    unknown = await (await client.get("/api/lifegraph", params={"q": "nobody at all"})).json()
    assert unknown["center"] is None and "isn't in your life graph yet" in unknown["spoken"]
    mission = basil.missions.board()["missions"][0]["name"]
    found = await (await client.get("/api/lifegraph", params={"q": mission})).json()
    assert found["center"]["label"] == mission and found["spoken"].startswith(mission)


async def test_lifegraph_trims_a_very_long_question(served) -> None:  # type: ignore[no-untyped-def]
    _, client = served
    out = await (await client.get("/api/lifegraph", params={"q": "z" * 500})).json()
    assert len(out["subject"]) == 60


async def test_outbound_names_hosts_and_never_paths_or_keys(served) -> None:  # type: ignore[no-untyped-def]
    basil, client = served
    basil.outbound.record("https://user:pw@api.example.com/v1/private-path?key=sk-not-real", "basil.test")
    reply = await client.get("/api/outbound")
    body = await reply.text()
    assert reply.status == 200 and "api.example.com" in body
    for secret in ("private-path", "sk-not-real", "user:pw"):
        assert secret not in body
