"""Spend sparkline + suggested cap: a daily cap worth setting, from the week's real spend. A suggestion only."""
from __future__ import annotations

from basil.trends import suggest_cap


def test_no_cap_set_suggests_one_above_the_busiest_day():
    out = suggest_cap([None, 0.42, 1.10, 0.35, None, 2.31, 0.80])
    assert out["suggested"] == 3.0  # 2.31 * 1.25 = 2.89 -> next 50 cents
    assert out["busiest"] == 2.31 and out["days"] == 5 and out["would_pause_days"] == 0
    assert out["note"] == "No cap set. $3.00/day covers your busiest day ($2.31) with room to spare."


def test_a_tight_cap_says_how_often_it_paused_background_thinking():
    out = suggest_cap([0.9, 1.4, 0.3, 1.8, 0.2, 0.4, 0.5], current=1.0)
    assert out["would_pause_days"] == 2 and out["suggested"] == 2.5
    assert out["note"] == ("Your $1.00 cap paused background thinking on 2 of the last 7 days; "
                           "$2.50 would cover them.")
    ok = suggest_cap([0.2, 0.3, 0.25], current=5.0)
    assert ok["note"] == "Your $5.00 cap covers every day this week (busiest $0.30)." and ok["suggested"] == 1.0


def test_too_little_data_suggests_nothing():
    assert suggest_cap([None, None, 0.5, 0.7, None]) is None
    assert suggest_cap([]) is None


async def test_trends_api_carries_the_suggestion(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        body = await (await client.get("/api/trends")).json()
        assert "spend_cap" in body and len(body["spend"]) == 7
    finally:
        await client.close()
        await basil.stop()
