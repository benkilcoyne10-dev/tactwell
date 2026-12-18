"""The autonomy ladder (autonomy/ladder.py): edges the other tests left open.

Who may reset it, what a damaged setting falls back to, how long the "done on my own" log is, the word limit on a
spoken change, which sentences are refused as fixed gates, and what the ladder tool returns.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from basil.autonomy.ladder import KEY, LOG_KEY, AutonomyLadder, register_ladder_tools


class Ctx:
    def __init__(self, source: str) -> None:
        self.source = source


class Registry:
    def __init__(self) -> None:
        self.tools: dict[str, Any] = {}

    def register(self, tool: Any) -> None:
        self.tools[tool.name] = tool


def test_a_damaged_setting_falls_back_to_the_defaults(db) -> None:  # type: ignore[no-untyped-def]
    db.set_setting(KEY, "{not json")
    db.set_setting(LOG_KEY, "[not json")
    ladder = AutonomyLadder(db)
    assert ladder.level("reminders") == "tell" and ladder.level("calendar_holds") == "ask"
    assert ladder.done() == []


def test_should_tell_for_each_level(db) -> None:  # type: ignore[no-untyped-def]
    ladder = AutonomyLadder(db)
    ladder.set_level("drafts", "do", "chat")
    ladder.set_level("reminders", "tell", "chat")
    ladder.set_level("staff_work", "ask", "chat")
    assert (ladder.should_tell("drafts"), ladder.should_tell("reminders"), ladder.should_tell("staff_work")) == \
        (False, True, True)


def test_status_marks_only_what_the_owner_set_and_shows_ten_done(db, clock) -> None:  # type: ignore[no-untyped-def]
    ladder = AutonomyLadder(db, clock)
    ladder.set_level("drafts", "do", "chat")
    for i in range(12):
        ladder.record("drafts", f"draft {i}")
    st = ladder.status()
    marks = {row["key"]: row["set_by_owner"] for row in st["levels"]}
    assert marks["drafts"] is True and marks["reminders"] is False
    assert len(st["done_on_my_own"]) == 10 and st["done_on_my_own"][0]["text"] == "draft 11"


def test_only_a_person_resets_and_a_reset_restores_defaults(db) -> None:  # type: ignore[no-untyped-def]
    ladder = AutonomyLadder(db)
    ladder.set_level("reminders", "ask", "chat")
    with pytest.raises(PermissionError):
        ladder.reset("skill")
    assert ladder.level("reminders") == "ask"
    ladder.reset("voice")
    assert ladder.level("reminders") == "tell"


def test_the_log_keeps_sixty_trims_text_and_stamps_the_time(db, clock) -> None:  # type: ignore[no-untyped-def]
    ladder = AutonomyLadder(db, clock)
    for i in range(61):
        ladder.record("reminders", f"item {i}")
    items = ladder.done()
    assert len(items) == 60 and items[0]["text"] == "item 60" and items[-1]["text"] == "item 1"
    assert items[0]["at"] == clock.now().isoformat(timespec="minutes")
    ladder.record("reminders", "x" * 250)
    assert len(ladder.done()[0]["text"]) == 200
    no_clock = AutonomyLadder(db)
    no_clock.record("drafts", "quiet")
    assert no_clock.done()[0]["at"] == ""


def test_week_review_counts_an_entry_exactly_a_week_old_and_shows_three_examples(db, clock) -> None:  # type: ignore[no-untyped-def]
    ladder = AutonomyLadder(db, clock)
    week_ago = (clock.now() - timedelta(days=7)).isoformat(timespec="minutes")
    db.set_setting(LOG_KEY, '[{"at": "%s", "category": "drafts", "text": "oldest"}]' % week_ago)
    for i in range(4):
        ladder.record("drafts", f"draft {i}")
    review = ladder.week_review()
    assert review["total"] == 5
    assert review["categories"][0]["examples"] == ["draft 3", "draft 2", "draft 1"]


def test_a_fourteen_word_change_is_read_and_fifteen_is_not(db) -> None:  # type: ignore[no-untyped-def]
    ladder = AutonomyLadder(db)
    fourteen = "reminders: just do it, and please keep doing that for me from now on"
    assert len(fourteen.split()) == 14
    assert ladder.parse(fourteen) == ("reminders", "do")
    fifteen = fourteen + " thanks"
    assert ladder.parse(fifteen) is None


def test_a_ladder_phrase_without_a_level_changes_nothing(db) -> None:  # type: ignore[no-untyped-def]
    ladder = AutonomyLadder(db)
    assert ladder.parse("reminders autonomy please") is None


def test_sending_can_never_be_moved_by_voice(db) -> None:  # type: ignore[no-untyped-def]
    ladder = AutonomyLadder(db)
    said = ladder.answer("send emails without asking", "chat")
    assert said is not None and "always wait for your yes" in said


def test_asking_first_is_allowed_even_when_money_is_named(db) -> None:  # type: ignore[no-untyped-def]
    ladder = AutonomyLadder(db)
    said = ladder.answer("reminders: ask first before you buy anything", "chat")
    assert said is not None and said.startswith("Done: for reminders")
    assert ladder.level("reminders") == "ask"


def test_spoken_reviews_name_two_groups_and_three_recent_items(db, clock) -> None:  # type: ignore[no-untyped-def]
    ladder = AutonomyLadder(db, clock)
    ladder.record("drafts", "drafted a")
    ladder.record("reminders", "reminder b")
    ladder.record("staff_work", "staff c")
    ladder.record("staff_work", "staff d")
    weekly = ladder.answer("what did you do on your own this week", "chat")
    assert weekly is not None and weekly.count(":") == 3  # the line, then two groups
    lately = ladder.answer("what did you do on your own", "chat")
    assert lately == "Done on my own lately: staff d. staff c. reminder b."


async def test_the_ladder_tool_reviews_changes_refuses_and_reports(db, clock) -> None:  # type: ignore[no-untyped-def]
    ladder = AutonomyLadder(db, clock)
    reg = Registry()
    register_ladder_tools(reg, ladder)
    tool = reg.tools["autonomy_ladder"].handler
    review = await tool({"review": True}, Ctx("chat"))
    assert set(review) >= {"since", "total", "categories", "line"}
    changed = await tool({"category": "drafts", "level": "do"}, Ctx("chat"))
    assert "note" in changed and ladder.level("drafts") == "do"
    refused = await tool({"category": "drafts", "level": "ask"}, Ctx("skill"))
    assert "only the user" in refused["error"] and ladder.level("drafts") == "do"
    only_category = await tool({"category": "drafts"}, Ctx("chat"))
    assert "note" in only_category and "error" not in only_category and ladder.level("drafts") == "do"
