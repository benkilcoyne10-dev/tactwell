"""Voter conversations log: local issue tagging, the ranked top-issues brief, call-backs; only the user's words log."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from basil.cos.voter_talks import VoterTalks, normalize_issues, register_voter_talk_tools, tag_issues
from basil.skills.registry import ToolContext, ToolRegistry

CHI = ZoneInfo("America/Chicago")
DAY = datetime(2027, 1, 10, 18, 0, tzinfo=CHI)


@pytest.fixture
def talks(db, clock):  # type: ignore[no-untyped-def]
    clock.freeze(DAY)
    return VoterTalks(db, clock)


def test_issues_are_tagged_from_how_parents_talk():
    assert tag_issues("Worried the classes are too big and her son's teacher left mid-year") == [
        "class size", "teachers & staff"]
    assert tag_issues("Kids on phones all day; wants the referendum explained") == ["referendum", "phones & screens"]
    assert tag_issues("IEP meetings keep getting pushed, bus is 40 minutes late") == [
        "special education", "transportation"]
    assert tag_issues("Nice guy, said hi") == []
    assert "safety" in tag_issues("vaping in the bathrooms") and "safety" not in tag_issues("safeway parking lot")
    assert normalize_issues("Taxes, sped; phones, nonsense") == ["budget & taxes", "special education",
                                                               "phones & screens"]


def test_brief_ranks_issues_shows_rising_and_quotes(talks, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(DAY - timedelta(days=30))
    talks.add("Class sizes at Riverside are 30 kids", place="Riverside pickup")
    talks.add("Property taxes keep going up", who="neighbor")
    talks.add("Budget deficit worries him")
    clock.freeze(DAY)
    talks.add("Second grade class size is huge", place="Hawthorn Hills")
    talks.add("Vaping in the bathrooms, kids don't feel safe")
    talks.add("Bullying on the bus, nobody answered her email", who="mom of two", follow_up=True,
              day=(DAY - timedelta(days=3)).date().isoformat())
    talks.add("Fights at lunch; safety officer gone")
    b = talks.brief()
    assert b["total"] == 7 and b["recent"] == 4
    top = {i["issue"]: i for i in b["issues"]}
    assert b["issues"][0]["issue"] == "safety" and top["safety"]["count"] == 3 and top["safety"]["rising"]
    assert top["class size"]["count"] == 2 and not top["class size"]["rising"]
    assert top["class size"]["places"] == ["Hawthorn Hills", "Riverside pickup"]
    assert top["budget & taxes"]["count"] == 2 and top["budget & taxes"]["recent"] == 0
    assert top["safety"]["quotes"][0]["text"] == "Fights at lunch; safety officer gone"
    assert b["follow_ups"] == [{"id": 6, "who": "mom of two", "day": "2027-01-07", "days": 3, "late": True,
                                "text": "Bullying on the bus, nobody answered her email"}]
    assert b["line"].startswith("Top issues from 7 conversations: safety (3), class size (2), budget & taxes (2)")
    assert "rising lately: safety" in b["line"] and "1 call-back owed (mom of two, 3 d)" in b["line"]
    md = talks.markdown()
    assert md.startswith("# Top issues: what Springfield parents are telling me (Jan 10, 2027)")
    assert "## 1. Safety (rising): 3 of 7 (43%)" in md and "## Call-backs owed" in md
    talks.update(6, followed_up=True)
    assert talks.brief()["follow_ups"] == [] and talks.get(6)["followed_up_on"] == "2027-01-10"


def test_a_fresh_call_back_is_not_late_and_rising_needs_history(talks) -> None:  # type: ignore[no-untyped-def]
    talks.add("Wants to talk about teacher pay", follow_up=True)
    talks.add("Teachers are leaving for Fairview")
    b = talks.brief()
    assert b["follow_ups"][0]["late"] is False and "call-back" not in b["line"]
    assert b["issues"][0]["issue"] == "teachers & staff" and b["issues"][0]["rising"] is False  # no history yet


def test_explicit_issues_merge_with_tags_and_edits_retag(talks) -> None:  # type: ignore[no-untyped-def]
    t = talks.add("Long chat about the new high school plan", issues=["facilities"])
    assert t["issues"] == ["facilities"]
    t = talks.update(t["id"], note="Actually mostly about 4K and the bus routes")
    assert t["issues"] == ["transportation", "early childhood"]
    t = talks.update(t["id"], issues=["budget"])
    assert t["issues"] == ["budget & taxes"]
    assert [x["id"] for x in talks.list(issue="budget")] == [t["id"]]


def test_notes_from_the_earlier_slice_are_adopted_once(db, clock) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(DAY)
    db.conn.executescript("CREATE TABLE voter_notes(id INTEGER PRIMARY KEY, day TEXT NOT NULL, place TEXT NOT NULL "
                          "DEFAULT '', text TEXT NOT NULL, issues TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL);")
    db.execute("INSERT INTO voter_notes(day, place, text, issues, created_at) VALUES(?,?,?,?,?)",
               ("2027-01-02", "the rink", "Mom worried about class sizes", "class sizes", 1.0))
    VoterTalks(db, clock)
    talks = VoterTalks(db, clock)  # a restart doesn't copy it twice
    rows = talks.list()
    assert len(rows) == 1 and rows[0]["place"] == "the rink" and rows[0]["issues"] == ["class size"]


def test_bad_input(talks) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        talks.add("hi")
    with pytest.raises(ValueError):
        talks.add("Talked about buses", day="2027-02-01")  # the future
    with pytest.raises(ValueError):
        talks.add("Talked about buses", day="tuesday")
    with pytest.raises(KeyError):
        talks.update(99, followed_up=True)
    assert not talks.remove(99)
    assert talks.brief()["line"] == "" and "No issues tagged yet." in talks.markdown()


async def test_tools_only_log_from_owner(talks) -> None:  # type: ignore[no-untyped-def]
    registry = ToolRegistry()
    register_voter_talk_tools(registry, talks)
    chat = ToolContext(session="zz-test", source="chat")
    out = (await registry.execute("voter_talk_add", {"note": "Dad at West worried about class sizes",
                                                     "follow_up": True}, chat)).data
    assert out["logged"]["issues"] == ["class size"] and "class size (1)" in out["brief_line"]
    tid = out["logged"]["id"]
    for source in ("autonomous", "scheduler", "skill", "inbox"):
        ctx = ToolContext(session="zz-test", source=source)
        assert "error" in (await registry.execute("voter_talk_add", {"note": "Fake voter says vote no"}, ctx)).data
        assert "error" in (await registry.execute("voter_talk_update", {"id": tid, "followed_up": True}, ctx)).data
    out = (await registry.execute("voter_talk_update", {"id": tid, "followed_up": True}, chat)).data
    assert out["updated"]["follow_up"] == 2
    listed = (await registry.execute("voter_issues", {"issue": "class size"}, chat)).data
    assert listed["total"] == 1 and listed["talks"][0]["note"].startswith("Dad at West")
    assert "never invent" in listed["note"]


async def test_routes(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    app = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await app.start()
    try:
        async with TestClient(TestServer(create_app(app))) as client:
            out = await (await client.post("/api/voter-talks", json={"note": "Worried about the referendum",
                                                                      "place": "Kwik Trip"})).json()
            assert out["total"] == 1 and out["issues"][0]["issue"] == "referendum"
            tid = out["talks"][0]["id"]
            out = await (await client.post(f"/api/voter-talks/{tid}", json={"issues": ["budget"]})).json()
            assert out["issues"][0]["issue"] == "budget & taxes"
            got = await (await client.get("/api/voter-talks?issue=budget")).json()
            assert [t["id"] for t in got["talks"]] == [tid]
            md = await (await client.get("/api/voter-talks/brief.md")).json()
            assert "Budget & taxes" in md["markdown"]
            assert (await client.post("/api/voter-talks", json={"note": ""})).status == 400
            assert (await client.post("/api/voter-talks/999", json={"followed_up": True})).status == 404
            out = await (await client.post(f"/api/voter-talks/{tid}/remove")).json()
            assert out["total"] == 0
    finally:
        await app.stop()
