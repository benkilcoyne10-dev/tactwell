"""Moonshot intake: one sentence → a checked mission draft held for the user's yes; a skeleton (labelled) with no model;
only the user's yes makes it a mission. Mocked model, no network."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from basil.clock import Clock
from basil.cos.missions import Missions
from basil.cos.moonshot import Moonshot, clean_draft, goal_from, spoken
from tests.conftest import CHICAGO

DRAFT = {"name": "Run a sub-20 5K", "outcome": "Run 5 km in under 20 minutes at a timed race.", "target": 1,
         "unit": "race", "deadline": "2027-05-01",
         "milestones": [{"date": "2027-01-15", "what": "Sub-23 time trial"}, {"date": "bad", "what": "Sub-21"},
                        {"what": ""}, "junk"],
         "metrics": ["weekly run minutes", "time-trial pace"],
         "first_moves": ["Log a 5K time trial Saturday", "Book two easy runs", "Pick the May race"],
         "risks": ["Franklin winter", "Lacrosse season load"], "competes_with": ["Strength"]}


class FakeClient:
    def __init__(self, text: str) -> None:
        self.text, self.calls = text, 0
        self.messages = self

    async def create(self, **kw):  # type: ignore[no-untyped-def]
        self.calls += 1
        assert "<goal>" in kw["messages"][0]["content"]
        return {"content": [{"type": "text", "text": self.text}], "model": kw["model"]}


def brain(text: str) -> SimpleNamespace:
    return SimpleNamespace(client=FakeClient(text), settings=SimpleNamespace(model="claude-opus-5-5"), available=True,
                           ledger=None, db=None, background_mode=lambda: "claude")


def missions_at(db) -> Missions:  # type: ignore[no-untyped-def]
    clock = Clock("America/Chicago")
    clock.freeze(datetime(2026, 11, 28, 9, tzinfo=CHICAGO))
    return Missions(db, clock)


def test_goal_phrases() -> None:
    assert goal_from("Basil, moonshot: run a sub-20 5K by May") == "run a sub-20 5K by May"
    assert goal_from("new mission - 10 paying coaching clients by March") == "10 paying coaching clients by March"
    assert goal_from("moonshot") is None and goal_from("what's the weather") is None


def test_clean_draft_drops_malformed_never_invents() -> None:
    d = clean_draft(DRAFT, "goal")
    assert d["milestones"] == [{"date": "2027-01-15", "what": "Sub-23 time trial"}, {"date": None, "what": "Sub-21"}]
    assert len(d["first_moves"]) == 3 and d["deadline"] == "2027-05-01" and d["target"] == 1
    bare = clean_draft({"target": -3, "deadline": "soon", "risks": "not a list"}, "Write a book")
    assert bare["name"] == "Write a book" and bare["target"] is None and bare["deadline"] is None
    assert bare["risks"] == [] and bare["first_moves"] == []


def test_draft_then_yes_makes_an_active_mission(db, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import basil.brain.jobs as jobs

    async def no_local(*a, **k):  # type: ignore[no-untyped-def]
        return None

    monkeypatch.setattr(jobs, "try_local", no_local)
    monkeypatch.setattr(jobs, "record_job", lambda *a, **k: None)
    m = missions_at(db)
    b = brain("Here you go:\n" + json.dumps(DRAFT))
    shot = Moonshot(db, m, b, time_fn=lambda: 1_800_000_000.0)
    d = asyncio.run(shot.draft("run a sub-20 5K by May"))
    assert d["mind"] == "claude" and b.client.calls == 1 and shot.drafts()[0]["id"] == d["id"]
    assert not any(x["name"] == "Run a sub-20 5K" for x in m._load())  # nothing made before his yes
    said = spoken(d)
    assert said.startswith("Draft mission: Run a sub-20 5K by May 1.") and "competes with Strength" in said
    with pytest.raises(PermissionError):
        shot.accept(d["id"], person=False)
    out = shot.accept(d["id"], person=True)
    made = next(x for x in m._load() if x["id"] == out["mission"]["id"])
    assert made["state"] == "active" and made["deadline"] == "2027-05-01" and made["why"].startswith("Moonshot:")
    assert made["plan"]["first_moves"][0] == "Log a 5K time trial Saturday" and shot.drafts() == []
    with pytest.raises(KeyError):
        shot.accept(d["id"], person=True)


def test_no_model_gives_a_labelled_skeleton(db) -> None:  # type: ignore[no-untyped-def]
    shot = Moonshot(db, missions_at(db), brain=None)
    d = asyncio.run(shot.draft("Open a gym in Springfield by 2028"))
    assert d["mind"] == "none" and d["first_moves"] == [] and "No model was reachable" in d["note"]
    assert "no model was reachable" in spoken(d)
    with pytest.raises(ValueError):
        asyncio.run(shot.draft("hi"))
    assert shot.discard(d["id"]) and shot.drafts() == []


async def test_hud_endpoints_draft_accept_discard(settings, fake_client) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app

    app = BasilApp(settings, client=fake_client, background=False)
    app.moonshot.brain = None  # the skeleton path: no model call in this test
    client = TestClient(TestServer(create_app(app)))
    await client.start_server()
    try:
        assert (await client.post("/api/moonshot", json={"goal": "hi"})).status == 400
        d = await (await client.post("/api/moonshot", json={"goal": "Open a gym in Springfield by 2028"})).json()
        drafts = (await (await client.get("/api/moonshot")).json())["drafts"]
        assert [x["id"] for x in drafts] == [d["id"]]
        made = await (await client.post(f"/api/moonshot/{d['id']}/accept")).json()
        assert made["mission"]["state"] == "active"
        assert (await client.post(f"/api/moonshot/{d['id']}/accept")).status == 404
        d2 = await (await client.post("/api/moonshot", json={"goal": "Write a book about service"})).json()
        assert (await (await client.post(f"/api/moonshot/{d2['id']}/discard")).json())["discarded"] is True
    finally:
        await client.close()
        app.db.close()


def test_garbage_model_reply_falls_back(db, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import basil.brain.jobs as jobs

    async def no_local(*a, **k):  # type: ignore[no-untyped-def]
        return None

    monkeypatch.setattr(jobs, "try_local", no_local)
    monkeypatch.setattr(jobs, "record_job", lambda *a, **k: None)
    shot = Moonshot(db, missions_at(db), brain("I can't do JSON today"))
    d = asyncio.run(shot.draft("Ten paying coaching clients by March"))
    assert d["note"] and d["name"] == "Ten paying coaching clients by March"
