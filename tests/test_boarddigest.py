"""Board meeting digests: scripted model (no network), cleaned output, dedupe, topic search, the user-only tool."""
from __future__ import annotations

import json

import pytest

from basil.cos.boarddigest import BoardDigests, clean_digest, register_board_tools
from basil.skills.registry import ToolContext, ToolRegistry
from tests.conftest import FakeAnthropic, text_message

DOC = ("Regular Board Meeting, the school district. 1. Approval of minutes. 2. Facilities: the board approved "
       "a $1.2 million roof replacement at Northside High, 6-1. 3. Referendum: administration presented options for "
       "an April operating referendum; no action taken. 4. Public comment on class sizes at Hewitt-Texas. ") * 2
OUT = {"headline": "Roof at West approved; referendum options aired",
       "items": [{"what": "Approved Northside High roof replacement", "status": "decided",
                  "why_it_matters": "A $1.2M capital cost in this year's budget.", "numbers": "$1.2 million; 6-1 vote",
                  "topics": ["Facilities", "budget"]},
                 {"what": "April operating referendum options presented", "status": "voted",  # bad status -> discussed
                  "why_it_matters": "Sets up the spring ballot question.", "numbers": "", "topics": ["referendum"]},
                 {"what": "  ", "status": "decided", "why_it_matters": "", "numbers": "", "topics": []}],  # dropped
       "questions": ["Would you support an operating referendum in April?"]}


class Brain:
    available = True

    def __init__(self, client):  # type: ignore[no-untyped-def]
        self.client = client


def test_clean_digest():
    d = clean_digest(OUT)
    assert len(d["items"]) == 2 and d["items"][1]["status"] == "discussed"
    assert d["items"][0]["topics"] == ["facilities", "budget"]


async def test_digest_saves_dedupes_and_searches(db, clock) -> None:  # type: ignore[no-untyped-def]
    client = FakeAnthropic([text_message(json.dumps(OUT))])
    bd = BoardDigests(db, Brain(client), clock)
    out = await bd.digest(DOC, "2026-12-14", "minutes", "Regular meeting")
    assert out["cached"] is False and out["digest"]["headline"].startswith("Roof at West")
    call = client.stream_calls[0]
    assert call["output_config"]["format"]["type"] == "json_schema" and "never guess" in call["system"]
    again = await bd.digest(DOC, "2026-12-14")
    assert again["cached"] is True and len(client.stream_calls) == 1  # same document isn't paid for twice
    hits = bd.search("referendum")
    assert [h["what"] for h in hits] == ["April operating referendum options presented"]
    assert hits[0]["meeting"] == "2026-12-14"
    assert bd.list()[0]["source_chars"] == len(DOC.strip())


async def test_bad_input_and_offline(db, clock) -> None:  # type: ignore[no-untyped-def]
    bd = BoardDigests(db, Brain(FakeAnthropic()), clock)
    with pytest.raises(ValueError):
        await bd.digest("too short", "2026-12-14")
    with pytest.raises(ValueError):
        await bd.digest(DOC, "next Monday")
    with pytest.raises(ValueError):
        await bd.digest(DOC, "2026-12-14", kind="memo")
    offline = Brain(FakeAnthropic())
    offline.available = False
    with pytest.raises(RuntimeError):
        await BoardDigests(db, offline, clock).digest(DOC, "2026-12-14")
    empty = BoardDigests(db, Brain(FakeAnthropic([text_message(json.dumps({"headline": "", "items": [],
                                                                            "questions": []}))])), clock)
    with pytest.raises(RuntimeError):
        await empty.digest(DOC + " extra", "2026-12-14")


async def test_routes(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app

    app = BasilApp(settings, FakeAnthropic([text_message(json.dumps(OUT))]), clock=clock, background=False,
                   mcp_config={})
    await app.start()
    try:
        async with TestClient(TestServer(create_app(app))) as client:
            assert (await client.post("/api/board-digests", json={"text": "short", "meeting": "2026-12-14"})).status == 400
            resp = await client.post("/api/board-digests", json={"text": DOC, "meeting": "2026-12-14"})
            if resp.status == 200:  # the test app's brain is available: the digest is saved
                did = (await resp.json())["id"]
                got = await (await client.get("/api/board-digests?topic=roof")).json()
                assert got["digests"][0]["id"] == did and got["items"][0]["status"] == "decided"
                assert (await client.post(f"/api/board-digests/{did}/remove")).status == 200
            else:
                assert resp.status == 503
            assert (await client.post("/api/board-digests/999/remove")).status == 404
    finally:
        await app.stop()


async def test_tools(db, clock) -> None:  # type: ignore[no-untyped-def]
    registry = ToolRegistry()
    register_board_tools(registry, BoardDigests(db, Brain(FakeAnthropic([text_message(json.dumps(OUT))])), clock))
    chat = ToolContext(session="zz-test", source="chat")
    auto = ToolContext(session="zz-test", source="autonomous")
    assert "error" in (await registry.execute("board_digest", {"text": DOC, "meeting": "2026-12-14"}, auto)).data
    out = (await registry.execute("board_digest", {"text": DOC, "meeting": "2026-12-14"}, chat)).data
    assert out["digest"]["items"][0]["status"] == "decided"
    listed = (await registry.execute("board_digests", {}, chat)).data
    assert listed["digests"][0]["meeting"] == "2026-12-14"
    topic = (await registry.execute("board_digests", {"topic": "roof"}, chat)).data
    assert topic["items"][0]["numbers"] == "$1.2 million; 6-1 vote"
