"""Home maintenance: jobs count from the date the user logged, never from a generic calendar; unlogged jobs stay silent."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from basil.clock import Clock
from basil.cos.headsup import HeadsUp
from basil.cos.housefacts import HouseFacts
from basil.cos.housemanual import HouseManual
from basil.cos.maintenance import Maintenance, heads_up_items, line, register_maintenance_tools
from basil.skills.registry import ToolContext, ToolRegistry
from tests.conftest import CHICAGO


def _clock(d: datetime = datetime(2026, 12, 10, 9, tzinfo=CHICAGO)) -> Clock:
    c = Clock("America/Chicago")
    c.freeze(d)
    return c


def test_nothing_logged_means_nothing_due(db) -> None:  # type: ignore[no-untyped-def]
    m = Maintenance(db, _clock())
    rows = m.jobs()
    assert all(r["status"] == "not_started" and r["next"] == "" for r in rows)
    assert heads_up_items(rows, date(2026, 12, 10)) == []


def test_counts_from_the_logged_date_with_his_interval(db) -> None:  # type: ignore[no-untyped-def]
    clock = _clock()
    facts = HouseFacts(db, clock)
    facts.set("furnace_filter", "16x25x1, MERV 8")
    m = Maintenance(db, clock, facts)
    row = m.log_done("changed the furnace filter", "2026-10-01", every_days=60)
    assert row["next"] == "2026-11-30" and row["status"] == "overdue" and row["days_left"] == -10
    assert row["detail"] == "size 16x25x1, MERV 8"
    assert line(row, date(2026, 12, 10)) == "Furnace filter 10 d past date (last Oct 1, every 60 d, size 16x25x1, MERV 8)"
    items = heads_up_items(m.jobs(), date(2026, 12, 10))
    assert len(items) == 1 and items[0]["kind"] == "home" and items[0]["tone"] == "warn"
    # done today: back to ok, and the line goes away
    row = m.log_done("furnace_filter")
    assert row["status"] == "ok" and row["next"] == "2027-02-08"
    assert heads_up_items(m.jobs(), date(2026, 12, 10)) == []
    # an older date never moves "last" backwards, but lands in history
    row = m.log_done("furnace_filter", "2026-11-01")
    assert row["last"] == "2026-12-10" and "2026-11-01" in row["history"]


def test_soon_window_and_validation(db) -> None:  # type: ignore[no-untyped-def]
    m = Maintenance(db, _clock())
    row = m.log_done("smoke detectors", "2026-11-15")  # every 30 d -> Dec 15
    assert row["key"] == "smoke_co_test" and row["status"] == "soon" and row["days_left"] == 5
    assert Maintenance.find("replaced the detector batteries")["key"] == "smoke_batteries"
    with pytest.raises(KeyError):
        m.log_done("mowed the roof")
    with pytest.raises(ValueError):
        m.log_done("gutters", "2027-01-01")
    assert m.set_interval("gutters", 3)["every_days"] == 7  # clamped


async def test_tool_and_headsup(db) -> None:  # type: ignore[no-untyped-def]
    clock = _clock()
    m = Maintenance(db, clock)
    reg = ToolRegistry()
    register_maintenance_tools(reg, m)
    run = reg.get("home_maintenance").handler
    out = await run({"action": "done", "job": "water heater", "date": "2025-12-01"}, ToolContext(source="voice"))
    assert out["logged"]["status"] == "overdue"
    assert "error" in await run({"action": "done", "job": "nonsense"}, ToolContext())
    hu = HeadsUp(clock, db)
    hu.maintenance = m
    assert any(i["kind"] == "home" and i["text"].startswith("Water heater flush") for i in await hu.items())


async def test_api(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        jobs = (await (await client.get("/api/house/maintenance")).json())["jobs"]
        assert len(jobs) == 6 and all(j["status"] == "not_started" for j in jobs)
        r = await (await client.post("/api/house/maintenance/gutters", json={"done": True})).json()
        assert r["last"] == clock.now().date().isoformat()
        assert (await client.post("/api/house/maintenance/gutters", json={"every_days": 91})).status == 200
        assert (await client.post("/api/house/maintenance/nope", json={})).status == 404
    finally:
        await client.close()
        await basil.stop()


def test_only_the_named_job_is_logged_done(db) -> None:  # type: ignore[no-untyped-def]
    clock = _clock()
    m = Maintenance(db, clock)
    manual = HouseManual(db, clock, maintenance=m)
    manual.save("water shutoff", place="by the water heater")
    manual.save("furnace filter", size="16x25x1")
    for said in ("I changed the oil filter today", "I replaced the water heater today",
                 "I replaced the smoke detector today", "I cleaned the furnace today"):
        assert manual.save_sentence(said), said
    assert all(r["status"] == "not_started" for r in m.jobs())
    kept = {e["thing"]: e.get("changed") for e in manual.entries()}
    assert not kept["water shutoff"] and not kept["furnace filter"] and kept["oil filter"] and kept["water heater"]
    for said in ("I changed the filter today", "I tested the smoke detectors today",
                 "I flushed the water heater today"):
        manual.save_sentence(said)
    done = {r["key"] for r in m.jobs() if r["last"]}
    assert done == {"furnace_filter", "smoke_co_test", "water_heater_flush"}
    assert {e["thing"]: e.get("changed") for e in manual.entries()}["furnace filter"]

