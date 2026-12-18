"""Reading into knowledge: extractive summaries filed by mission, searchable, added only by the user."""
from __future__ import annotations

from types import SimpleNamespace

from basil.cos.reading import Reading, mission_of, register_reading_tools, summarize

ARTICLE = ("How first-time coaches land their first paying clients. Most new coaching businesses win their first "
           "clients through referrals, so a coach who asks happy clients early has an edge. Coaches who offer a free "
           "trial session turn more leads into paying clients. The weather was nice that week in Springfield. Clients in "
           "small towns reward coaches who show up at the gym for months before the launch. A fancy website matters "
           "less than most coaches think. A coach who tracks every client conversation knows which offers work.")


def test_summary_is_the_pieces_own_sentences_in_order() -> None:
    s = summarize(ARTICLE)
    picked = [x for x in ARTICLE.split(". ") if x.rstrip(".") and x.rstrip(".") in s]
    assert len(picked) == 3 and "weather" not in s
    assert s.index(picked[0]) < s.index(picked[1]) < s.index(picked[2])
    assert summarize("Too short to trim. Only two sentences here in total.") == \
        "Too short to trim. Only two sentences here in total."




async def test_save_search_and_only_owner_adds(db) -> None:  # type: ignore[no-untyped-def]
    from basil.skills.registry import ToolRegistry

    reading = Reading(db)
    registry = ToolRegistry()
    register_reading_tools(registry, reading)
    tool = registry.get("reading")
    refused = await tool.handler({"action": "save", "text": ARTICLE}, SimpleNamespace(source="autonomous"))
    assert "only the user" in refused["error"]
    saved = (await tool.handler({"action": "save", "text": ARTICLE, "url": "https://example.org/a",
                                 "title": "Landing your first clients"}, SimpleNamespace(source="chat")))["saved"]
    assert saved["mission"] == "Acme Coaching launch" and saved["url"] == "https://example.org/a"
    short = await tool.handler({"action": "save", "text": "https://example.org/b"}, SimpleNamespace(source="chat"))
    assert "paste the article" in short["error"]
    hits = (await tool.handler({"query": "free trial"}, SimpleNamespace(source="chat")))["results"]
    assert [h["title"] for h in hits] == ["Landing your first clients"]
    assert reading.search(mission="the business")[0]["id"] == saved["id"]
    assert reading.search("lacrosse drills") == [] and reading.search(mission="strength") == []
    assert (await tool.handler({"action": "remove", "id": saved["id"]}, SimpleNamespace(source="chat")))["removed"]


async def test_a_shared_link_is_kept_with_a_line_and_tags_and_found_later(db) -> None:  # type: ignore[no-untyped-def]
    r = Reading(db)
    out = await r.instant("save this link: https://www.example.com/blog/sled-push-programming?utm=1", True)
    assert out is not None and out[0].startswith("Bookmarked: Sled push programming. Tags: ")
    assert "example" in out[0]
    saved = r.search("sled")[0]
    assert saved["title"] == "Sled push programming" and "sled" in saved["tags"]
    await r.instant("bookmark The sled guide https://www.example.com/blog/sled-push-programming?utm=1", True)
    assert [x["title"] for x in r.search("sled")] == ["The sled guide"]  # the same link: one entry
    found = await r.instant("find my bookmarks about sleds", True)
    assert found is not None and "sled-push-programming" in found[0]
    assert "No saved links about taxes" in (await r.instant("what links did I save about taxes?", True))[0]
    # not a person, or no link: the brain gets it
    assert await r.instant("bookmark https://example.com/a-b", False) is None
    assert await r.instant("save the page I was reading", True) is None
