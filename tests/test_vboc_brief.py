"""The brief for Dana: leads and funding first, only the user's own words added, shown with the meeting."""
from __future__ import annotations

from basil.brain.taint import ALWAYS_OK
from basil.cos.dossier import _ASK as DOSSIER_ASK
from basil.cos.meetingprep import MeetingPrep
from basil.cos.vbocbrief import ASK, brief, register_vboc_tools
from basil.skills.registry import ToolRegistry


def test_leads_and_funding_come_first_and_drafts_or_blanks_stay_out() -> None:
    text = brief({"audience": {"text": "A starting-point draft", "source": "starting point"},
                  "promise": {"text": "Stronger in 12 weeks [more]", "edited": True}, "evidence": {"clients": 0}})
    assert "leads and funding" in text.split(".")[0]
    assert "starting-point" not in text and "12 weeks" not in text and "client board" not in text
    mine = brief({"audience": {"text": "Veterans and lacrosse players", "edited": True}, "evidence": {"clients": 1}})
    assert mine.endswith("Veterans and lacrosse players. I have 1 person on my client board so far.")
    assert "\n" not in mine


def test_only_the_brief_phrases_ask_for_it() -> None:
    for said in ("what's my VBOC brief?", "draft the brief for Dana", "MSBC call brief"):
        assert ASK.search(said)
    assert not ASK.search("brief me on MSBC") and DOSSIER_ASK.match("brief me on msbc")


def test_the_meeting_prep_card_carries_it_for_that_call_only(db, clock) -> None:  # type: ignore[no-untyped-def]
    prep = MeetingPrep(db, clock)
    prep.vboc = lambda: "THE BRIEF"
    call = prep.gather([{"kind": "name", "term": "Dana", "label": "Dana"}], {"title": "VBOC call with Dana"})
    assert call["memories"][0] == "THE BRIEF"
    assert "THE BRIEF" not in prep.gather([{"kind": "name", "term": "Sam", "label": "Sam"}],
                                          {"title": "Lift with Sam"})["memories"]


async def test_the_tool_reads_the_offer_page() -> None:
    class Offer:
        def page(self) -> dict[str, object]:
            return {}

    registry = ToolRegistry()
    register_vboc_tools(registry, Offer())
    out = await registry.get("vboc_brief").handler({}, None)
    assert out["brief"].startswith("Dana,") and "vboc_brief" in ALWAYS_OK
