"""Client CRM: stages with dated history, touchpoints due, quiet paying clients, trial day; only the user's words."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from basil.cos.crm import ClientCRM, register_crm_tools
from basil.cos.trials import TrialFunnel
from basil.skills.registry import ToolContext, ToolRegistry

CHI = ZoneInfo("America/Chicago")
DAY = datetime(2027, 1, 4, 9, 0, tzinfo=CHI)


@pytest.fixture
def crm(db, clock):  # type: ignore[no-untyped-def]
    clock.freeze(DAY)
    return ClientCRM(db, clock, TrialFunnel(db, clock))


def test_removing_a_client_takes_their_rows_too(crm, db) -> None:  # type: ignore[no-untyped-def]
    """Security review, SR25: a former client's form link and quotes stayed."""
    gone, kept = crm.add("Alex Rivera"), crm.add("Sam Lee")
    db.execute("CREATE TABLE IF NOT EXISTS testimonials(client_id INTEGER, name TEXT, words TEXT)")
    for who in (gone, kept):
        db.execute("INSERT INTO testimonials(client_id, name, words) VALUES(?, ?, 'great')", (who["id"], who["name"]))
    assert crm.remove(gone["id"])
    assert [r["client_id"] for r in db.query("SELECT client_id FROM testimonials")] == [kept["id"]]


def test_pipeline_history_and_start_date(crm, clock) -> None:  # type: ignore[no-untyped-def]
    alex = crm.add("Alex Rivera", goal="drop 20 lb before summer", note="met at the gym")
    assert alex["stage"] == "lead" and alex["notes"][0]["text"] == "met at the gym"
    with pytest.raises(ValueError):
        crm.add("alex rivera")
    clock.freeze(DAY + timedelta(days=3))
    crm.update(alex["id"], stage="trial")
    clock.freeze(DAY + timedelta(days=17))
    alex = crm.update(alex["id"], stage="paying")
    assert alex["start_date"] == "2027-01-21"
    assert [h["stage"] for h in alex["history"]] == ["lead", "trial", "paying"]
    clock.freeze(DAY + timedelta(days=17 + 15))
    assert crm.board()["clients"][0]["weeks_in"] == 2
    alex = crm.update(alex["id"], stage="alumni")
    assert alex["next_touch"] == "" and alex["history"][-1] == {"day": "2027-02-05", "stage": "alumni"}


def test_touchpoints_due_and_quiet_paying_clients(crm, clock) -> None:  # type: ignore[no-untyped-def]
    sam = crm.add("Sam", stage="paying")
    jo = crm.add("Jo", stage="lead")
    crm.update(jo["id"], next_touch="2027-01-06", next_what="send the intake form")
    clock.freeze(DAY + timedelta(days=4))  # Jan 8: Jo's touchpoint 2 days late
    b = crm.board()
    assert b["due"] == [{"id": jo["id"], "name": "Jo", "what": "send the intake form", "late": 2}]
    assert b["quiet"] == []
    assert b["line"] == "1 lead · 1 paying; due: Jo (send the intake form, 2 d late)"
    crm.update(jo["id"], touched=True)  # doing it clears it
    assert crm.board()["due"] == [] and crm.get(jo["id"])["next_touch"] == ""
    clock.freeze(DAY + timedelta(days=15))
    b = crm.board()
    assert b["quiet"] == [{"id": sam["id"], "name": "Sam", "days": 15}] and "no touch in 15 d: Sam" in b["line"]
    crm.update(sam["id"], note="Week 2 check-in: squat up 10 lb")
    assert crm.board()["quiet"] == []


def test_trial_day_comes_from_the_funnel(crm, db, clock) -> None:  # type: ignore[no-untyped-def]
    crm.trials.add("Pat", start="2027-01-01")
    crm.add("Pat", stage="trial")
    row = next(r for r in crm.board()["clients"] if r["name"] == "Pat")
    assert row["trial"] == "trial day 4 of 14"


def test_bad_input(crm) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        crm.add("A")
    with pytest.raises(ValueError):
        crm.add("Someone", stage="vip")
    c = crm.add("Someone")
    with pytest.raises(ValueError):
        crm.update(c["id"], next_touch="soon")
    with pytest.raises(KeyError):
        crm.update(99, touched=True)
    assert not crm.remove(99)


async def test_tools_only_change_from_owner(crm) -> None:  # type: ignore[no-untyped-def]
    registry = ToolRegistry()
    register_crm_tools(registry, crm)
    chat = ToolContext(session="zz-test", source="chat")
    out = (await registry.execute("client_add", {"name": "Riley", "goal": "first pull-up"}, chat)).data
    assert out["added"]["goal"] == "first pull-up"
    out = (await registry.execute("client_update", {"name": "riley", "stage": "trial",
                                                    "next_touch": "2027-01-07", "next_what": "day 3 check-in"}, chat)).data
    assert out["updated"]["stage"] == "trial" and out["updated"]["next_touch"] == "2027-01-07"
    for source in ("autonomous", "scheduler", "skill", "inbox"):
        ctx = ToolContext(session="zz-test", source=source)
        assert "error" in (await registry.execute("client_add", {"name": "Spam Lead"}, ctx)).data
        assert "error" in (await registry.execute("client_update", {"name": "Riley", "stage": "lost"}, ctx)).data
    listed = (await registry.execute("clients", {}, chat)).data
    assert listed["counts"]["trial"] == 1 and "Private" in listed["note"]
    assert (await registry.execute("clients", {"name": "Riley"}, chat)).data["client"]["name"] == "Riley"


async def test_routes(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await app.start()
    try:
        async with TestClient(TestServer(create_app(app))) as client:
            out = await (await client.post("/api/crm", json={"name": "Alex", "goal": "bench 225"})).json()
            cid = out["clients"][0]["id"]
            out = await (await client.post(f"/api/crm/{cid}", json={"stage": "paying"})).json()
            assert out["counts"]["paying"] == 1
            assert (await client.post("/api/crm", json={"name": ""})).status == 400
            assert (await client.post("/api/crm/999", json={"stage": "lost"})).status == 404
            out = await (await client.post(f"/api/crm/{cid}/remove")).json()
            assert out["clients"] == []
    finally:
        await app.stop()


def test_a_shorter_name_is_not_a_longer_one(crm) -> None:  # type: ignore[no-untyped-def]
    crm.add("Joanna Reed")
    assert crm.find("Ann") is None and crm.find("Joanna")["name"] == "Joanna Reed"
