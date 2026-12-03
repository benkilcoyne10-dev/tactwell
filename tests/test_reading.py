"""Reading into knowledge: extractive summaries filed by mission, searchable, added only by the user."""
from __future__ import annotations

from types import SimpleNamespace

from basil.cos.reading import Reading, mission_of, register_reading_tools, summarize

ARTICLE = ("How first-time school board candidates win local races. Most school board races are decided by a few "
           "hundred votes, so a campaign that knocks on doors early has an edge. Candidates who collect extra "
           "nomination signatures avoid being knocked off the ballot by invalid lines. The weather was nice that "
           "week in Springfield. Voters in school board elections reward candidates who show up at board meetings "
           "for months before the election. Yard signs matter less than most campaigns think. A campaign that "
           "tracks every voter conversation knows which issues are rising.")


def test_summary_is_the_pieces_own_sentences_in_order() -> None:
    s = summarize(ARTICLE)
    picked = [x for x in ARTICLE.split(". ") if x.rstrip(".") and x.rstrip(".") in s]
    assert len(picked) == 3 and "weather" not in s
    assert s.index(picked[0]) < s.index(picked[1]) < s.index(picked[2])
    assert summarize("Too short to trim. Only two sentences here in total.") == \
        "Too short to trim. Only two sentences here in total."


def test_mission_needs_more_than_a_passing_word() -> None:
    assert mission_of(ARTICLE) == "school-board"
    assert mission_of("We got home late and watched a movie about space travel and dinosaurs.") == ""
    assert mission_of("Progressive overload in strength training: add weight at the gym each week of lifting.") == "strength"


async def test_save_search_and_only_owner_adds(db) -> None:  # type: ignore[no-untyped-def]
    from basil.skills.registry import ToolRegistry

    reading = Reading(db)
    registry = ToolRegistry()
    register_reading_tools(registry, reading)
    tool = registry.get("reading")
    refused = await tool.handler({"action": "save", "text": ARTICLE}, SimpleNamespace(source="autonomous"))
    assert "only the user" in refused["error"]
    saved = (await tool.handler({"action": "save", "text": ARTICLE, "url": "https://example.org/a",
                                 "title": "Winning a school board race"}, SimpleNamespace(source="chat")))["saved"]
    assert saved["mission"] == "School board seat" and saved["url"] == "https://example.org/a"
    short = await tool.handler({"action": "save", "text": "https://example.org/b"}, SimpleNamespace(source="chat"))
    assert "paste the article" in short["error"]
    hits = (await tool.handler({"query": "nomination signatures"}, SimpleNamespace(source="chat")))["results"]
    assert [h["title"] for h in hits] == ["Winning a school board race"]
    assert reading.search(mission="the campaign")[0]["id"] == saved["id"]
    assert reading.search("lacrosse drills") == [] and reading.search(mission="coaching") == []
    assert (await tool.handler({"action": "remove", "id": saved["id"]}, SimpleNamespace(source="chat")))["removed"]
