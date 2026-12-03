"""Checks that couldn't run: a failing or stale source is named in Systems and the brief; never-set-up ones aren't."""
from __future__ import annotations

import json
import time
from typing import Any

from basil.unchecked import clause, not_checked

NOW = 1_800_000_000.0


def _n(key: str, label: str, status: str, detail: str, last_ok: float | None = None, error: str = "") -> dict[str, Any]:
    return {"key": key, "label": label, "status": status, "detail": detail, "last_ok": last_ok, "error": error}


def test_failing_and_stale_are_listed_not_set_up_is_not() -> None:
    nodes = [
        _n("brain", "Brain", "green", "claude-opus-5-5", NOW - 60),
        _n("garmin", "Garmin", "amber", "sync is stale", NOW - 3 * 86400),
        _n("google", "Google", "red", "mail scan failed", NOW - 5 * 3600, "invalid_grant: token expired"),
        _n("house", "Home Assistant", "amber", "simulator (Green not set up)"),
        _n("push", "Push", "red", "last delivery failed"),  # not a check source
    ]
    out = not_checked(nodes, NOW)
    assert [o["key"] for o in out] == ["garmin", "google"]
    assert out[0]["why"] == "Garmin sync is stale, last worked 3 days ago" and out[0]["checks"] == "recovery and sleep"
    assert out[1]["error"].startswith("invalid_grant")
    line = clause(out)
    assert line.startswith("Not checked: recovery and sleep (Garmin sync is stale")
    assert clause([]) == ""


def test_idle_house_and_never_synced_are_quiet() -> None:
    nodes = [_n("house", "Home Assistant", "amber", "no changes lately", NOW - 7 * 3600),
             _n("garmin", "Garmin", "amber", "never synced"), _n("google", "Google", "amber", "demo calendar"),
             _n("house", "Home Assistant", "red", "last try failed", NOW - 2 * 3600, "connection refused")]
    out = not_checked(nodes, NOW)
    assert len(out) == 1 and out[0]["checks"] == "locks, garage and house alerts" and "2 h ago" in out[0]["why"]


async def test_brief_and_api_carry_it(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        # Garmin was set up and its last sync failed: recovery wasn't really checked
        basil.db.set_setting("garmin.last_sync", json.dumps({"ok": False, "error": "429 rate limited",
                                                              "at": time.time() - 3600}))
        assert any(m["key"] == "garmin" for m in basil.not_checked())
        data = await basil.briefing.gather()
        assert data["not_checked"][0]["checks"] == "recovery and sleep"
        assert "Not checked: recovery and sleep (Garmin sync failed" in basil.briefing.plain_text(data)
        client = TestClient(TestServer(create_app(basil)))
        await client.start_server()
        try:
            feed = await (await client.get("/api/servicemap")).json()
            assert [m["key"] for m in feed["not_checked"]] == ["garmin"]
        finally:
            await client.close()
    finally:
        await basil.stop()
