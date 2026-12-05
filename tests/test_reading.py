"""Reading into knowledge: extractive summaries filed by mission, searchable, added only by the user."""
from __future__ import annotations

from types import SimpleNamespace

from basil.cos.reading import Reading, mission_of, register_reading_tools, summarize

ARTICLE = ("How first-time garden club candidates win local races. Most garden club races are decided by a few "
           "hundred votes, so a project that knocks on doors early has an edge. Candidates who collect extra "
           "application signatures avoid being knocked off the ballot by invalid lines. The weather was nice that "
           "week in Springfield. Members in garden club elections reward candidates who show up at board meetings "
           "for months before the election. Yard signs matter less than most projects think. A project that "
           "tracks every member conversation knows which issues are rising.")


def test_summary_is_the_pieces_own_sentences_in_order() -> None:
    s = summarize(ARTICLE)
    picked = [x for x in ARTICLE.split(". ") if x.rstrip(".") and x.rstrip(".") in s]
    assert len(picked) == 3 and "weather" not in s
    assert s.index(picked[0]) < s.index(picked[1]) < s.index(picked[2])
    assert summarize("Too short to trim. Only two sentences here in total.") == \
        "Too short to trim. Only two sentences here in total."




