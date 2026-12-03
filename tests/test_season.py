"""Lacrosse season: routine key dates that don't nag, and paperwork that moves from the user to the district to done."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from basil.cos.board import OpenLoops
from basil.cos.keydates import KeyDates
from basil.cos.season import Season, register_season_tools
from basil.skills.registry import ToolContext, ToolRegistry

NOW = datetime(2027, 3, 15, 9, 0, tzinfo=ZoneInfo("America/Chicago"))  # a Monday


@pytest.fixture
def season(db, clock, tmp_path):  # type: ignore[no-untyped-def]
    clock.freeze(NOW)
    return Season(KeyDates(tmp_path / "key_dates.yaml", clock), OpenLoops(db), clock)


async def test_events_are_key_dates_that_stay_quiet(season) -> None:  # type: ignore[no-untyped-def]
    season.keydates.add("2027-03-20", "Filing fee due")
    added = season.add("practice", "2027-03-15", "15:30", until="2027-03-28", weekdays=["Tuesday", "thu"])
    assert added == ["2027-03-16", "2027-03-18", "2027-03-23", "2027-03-25"]
    season.add("game", "2027-03-19", "16:30", "D.C. Evergreen")
    # countdowns, crunch weeks and the brain's context read upcoming(): the season isn't in it
    titles = [d["title"] for d in season.keydates.upcoming(30)]
    assert "Filing fee due" in titles and not [x for x in titles if x.startswith("Lacrosse")]
    assert len([d for d in season.keydates.all() if d.get("routine")]) == 5
    assert (await season.instant("When's the next lacrosse game?", True))[0] == \
        "Lacrosse game: D.C. Evergreen in 4 days (Fri Mar 19 4:30 PM)."
    assert (await season.instant("what's the lacrosse schedule", True))[0].endswith("1 more after that.")
    assert season.cancel("2027-03-18", "practice") == ["Lacrosse practice"]
    assert season.cancel("2027-03-20") == []  # never touches a date that isn't a season event
    assert len(season.schedule("practice")) == 3


@pytest.mark.parametrize("args", [
    ("scrimmage", "2027-03-20"), ("game", "2027-03-01"), ("game", "2028-03-20"),
    ("practice", "2027-03-16", "", "", "2027-03-30"), ("game", "2027-03-20", "4pm"),
    ("practice", "2027-03-16", "", "", "2027-03-17", ["sun"])])
def test_bad_events_write_nothing(season, args) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        season.add(*args)
    assert season.schedule() == []


async def test_paperwork_moves_to_the_district_then_closes(season) -> None:  # type: ignore[no-untyped-def]
    assert (await season.instant("lacrosse paperwork", True))[0] == "No lacrosse paperwork is open."
    await season.step("Background check", "todo", "2027-03-22")
    assert (await season.instant("where's my lacrosse paperwork?", True))[0] == \
        "Background check, yours to send, due Mar 22."
    await season.step("background check", "sent")
    assert [(p["name"], p["step"], p["due"]) for p in season.paperwork()] == [("Background check", "sent", "")]
    assert season.loops.list("open")[0]["who"] == "the school district"
    await season.step("Background check", "done")
    assert season.paperwork() == []
    with pytest.raises(ValueError):
        await season.step("Background check", "done")


async def test_only_owner_changes_it(season) -> None:  # type: ignore[no-untyped-def]
    assert await season.instant("lacrosse schedule", person=False) is None
    registry = ToolRegistry()
    register_season_tools(registry, season)
    assert not registry.get("lacrosse_change").skill_callable
    out = await registry.execute("lacrosse_change", {"action": "add", "kind": "game", "date": "2027-03-20"},
                                 ToolContext(source="scheduler"))
    assert "only" in out.content and season.schedule() == []


def test_a_practice_that_already_started_is_not_next(season, clock) -> None:  # type: ignore[no-untyped-def]
    season.add("practice", "2027-03-16", "15:30")
    season.add("practice", "2027-03-18", "15:30")
    clock.freeze(NOW.replace(month=3, day=16, year=2027, hour=20))
    assert [e["date"] for e in season.schedule("practice")] == ["2027-03-18"]
