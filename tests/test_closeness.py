"""Closeness by channel: personal where only the user sees or hears it, practical-first on a shared voice station."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from basil.brain.persona import build_system_prompt
from basil.cos.bond import Bond
from basil.cos.closeness import (DECK, PRIVATE, SHARED, Closeness, channel, channel_line,
                                 register_closeness_tools)
from basil.skills.registry import ToolContext, ToolRegistry

CHI = ZoneInfo("America/Chicago")
NEVER = ("stale", "broken", "neglected", "you should", "haven't talked")


class Mood:
    def __init__(self, feeling: str = "calm", why: str = "it's a quiet stretch", also: Any = ()) -> None:
        self.mood = {"feeling": feeling, "why": why, "also": list(also)}

    async def now(self) -> dict[str, Any]:
        return self.mood


class Learning:
    """A stand-in for the memory: what was stated and what was forgotten, by id."""

    def __init__(self) -> None:
        self.kept: dict[int, str] = {}
        self.store = SimpleNamespace(forget=lambda i: self.kept.pop(i, None) is not None)

    def stated(self, content: str, **kw: Any) -> int:
        self.kept[len(self.kept) + 1] = content
        return len(self.kept)


@pytest.fixture
def close(db, clock):  # type: ignore[no-untyped-def]
    db.set_setting("persona.closeness", "close")  # the user chose the closest setting; warm is the default
    return Closeness(db, clock, Bond(db, clock), Mood(), Learning())


# ------------------------------------------------------------------ the one flag
@pytest.mark.parametrize("source, room, want", [
    ("chat", None, PRIVATE), ("hud", None, PRIVATE), ("cli", None, PRIVATE), ("user", None, PRIVATE),
    ("voice", "phone", PRIVATE),  # the phone app answers on their phone
    ("voice", "living_room", SHARED), ("voice", "tablet", SHARED), ("voice", None, SHARED),
    ("autonomous", None, ""), ("scheduler", None, ""), ("email", None, ""),
])
def test_the_channel(source: str, room: Any, want: str) -> None:
    assert channel(source, room) == want


def test_the_channel_lines_say_which_side() -> None:
    assert channel_line(PRIVATE).startswith("channel: private") and channel_line(SHARED).startswith("channel: shared")
    assert "nothing personal" in channel_line(SHARED) and channel_line("") == ""


def test_the_persona_has_both_sides_and_keeps_its_guardrails() -> None:
    prompt = build_system_prompt("the user")
    assert "channel: private" in prompt and "channel: shared" in prompt
    assert "Practical first with no exceptions: answer and stop." in prompt
    assert "Close is never needy" in prompt and "never invent a person, a relationship" in prompt
    assert "not human emotions" in prompt and "not a substitute" in prompt  # honest about feelings, glad of their people
    assert "Practical first. Most of what the user says" in prompt  # the practical-first rules are still there


def test_the_persona_holds_the_lines_for_someone_it_has_never_met() -> None:
    prompt = build_system_prompt("friend")
    assert "You never claim or imply you're human" in prompt
    assert "Their real relationships come first" in prompt and "never compete with" in prompt
    assert "call or text 988" in prompt and "the local emergency number" in prompt and "someone they trust" in prompt
    assert "no streak pressure, no guilt or score-keeping for time away" in prompt
    assert "kept on their computer" in prompt and "forget it and say it's gone" in prompt
    assert 'never an "AI friend", never a replacement for anyone in their life' in prompt
    assert "chief of staff, and one who really knows them" in prompt
    low = prompt.lower()
    for bait in ("i missed you so", "don't leave", "come back soon", "your streak"):
        assert bait not in low


# ------------------------------------------------------------------ a shared station gets nothing personal
@pytest.mark.parametrize("room", ["living_room", "tablet", None])
async def test_a_shared_station_gets_the_channel_line_and_nothing_else(close: Closeness, room: Any) -> None:
    close.bond.add_moment("Closed on the house and ate pizza on the floor")
    close.mood = Mood("concerned", "your readiness is down at 41")
    assert await close.context("we closed on the house today", "voice", room) == [channel_line(SHARED)]
    assert close.db.get_setting("closeness.checkin_day", "") == ""  # nothing was spent out loud


async def test_a_turn_nobody_spoke_gets_nothing(close: Closeness) -> None:
    close.mood = Mood("proud", "you knocked out 3 plan steps today")
    assert await close.context("garage door opened", "autonomous") == []


# ------------------------------------------------------------------ private: a moment that fits
async def test_a_moment_comes_back_when_it_fits_what_he_said(close: Closeness) -> None:
    close.bond.add_moment("Closed on the house and ate pizza on the floor", "2026-11-20")
    close.bond.add_moment("First client signed for the gym", "2026-11-22")
    assert [m["text"] for m in close.moments_for("thinking about the house closing again")] == [
        "Closed on the house and ate pizza on the floor"]
    assert close.moments_for("turn off the kitchen light") == [] and close.moments_for("") == []
    lines = await close.context("that pizza place by the house", "chat")
    assert lines[0] == channel_line(PRIVATE)
    assert "2026-11-20: Closed on the house and ate pizza on the floor" in lines[1] and "if it fits" in lines[1]


# ------------------------------------------------------------------ private: noticing, once a day
@pytest.mark.parametrize("feeling, why, how", [
    ("concerned", "your readiness is down at 41", "noticed, not fixed"),
    ("gentle", "you're running a bit low", "noticed, not fixed"),
    ("proud", "you knocked out 3 plan steps today", "a proper well done"),
    ("focused", "“Forward mail” is past its date", "no pressure"),
    ("glad you're back", "it's been 5 days since we talked", "Never count the days at them"),
])
async def test_a_friend_notices_once_a_day(close: Closeness, clock: Any, feeling: str, why: str, how: str) -> None:
    close.mood = Mood(feeling, why)
    first = await close.check_in()
    assert why in first and how in first and "No guilt" in first
    for word in NEVER:
        assert word not in first.lower()
    assert await close.check_in() == ""  # once today
    clock.freeze(datetime(2026, 11, 27, 9, 0, tzinfo=CHI))
    assert why in await close.check_in()  # and again tomorrow


async def test_a_quiet_day_gets_no_check_in_but_a_quieter_signal_counts(close: Closeness) -> None:
    for feeling in ("calm", "curious", "content", "excited"):
        close.mood = Mood(feeling, "nothing much")
        assert await close.check_in() == ""
    close.mood = Mood("excited", "you're flying soon", also=[{"feeling": "gentle", "why": "you're running a bit low"}])
    assert "you're running a bit low" in await close.check_in()
    assert await Closeness(close.db, close.clock).check_in() == ""  # no mood wired: nothing


# ------------------------------------------------------------------ private: one question a day, typed only
async def test_one_question_a_day_typed_only(close: Closeness, clock: Any) -> None:
    assert await close.context("hey", "voice", "phone") == [channel_line(PRIVATE)]  # never out loud, even on their phone
    lines = await close.context("hey", "hud")
    assert DECK[0] in lines[1] and "keep_answer" in lines[1] and "forget that" in lines[1]
    assert await close.context("hey again", "chat") == [channel_line(PRIVATE)]  # not a second one today
    clock.freeze(datetime(2026, 11, 27, 9, 0, tzinfo=CHI))
    assert DECK[1] in (await close.context("morning", "chat"))[1]  # the next one, never a repeat


async def test_a_check_in_and_a_question_never_share_a_reply(close: Closeness) -> None:
    close.mood = Mood("proud", "you knocked out 3 plan steps today")
    lines = await close.context("hey", "chat")
    assert len(lines) == 2 and "you noticed" in lines[1]
    assert DECK[0] in (await close.context("hey", "chat"))[1]  # the question waits for the next reply


def test_the_deck_runs_out_quietly_and_asks_about_him_only(close: Closeness, clock: Any) -> None:
    for day in range(len(DECK)):
        clock.freeze(datetime(2026, 12, 1 + day, 9, 0, tzinfo=CHI))
        assert close.question()["question"] == DECK[day]
    clock.freeze(datetime(2026, 12, 20, 9, 0, tzinfo=CHI))
    assert close.question() is None
    for q in DECK:  # no person, no relationship they haven't named, nothing medical
        for word in ("girlfriend", "mom", "sister", "family", "health", "feel about me", *NEVER):
            assert word not in q.lower()


# ------------------------------------------------------------------ their answer is kept, and "forget that" is easy
async def test_an_answer_is_kept_in_his_words_and_forget_that_removes_it(close: Closeness) -> None:
    with pytest.raises(ValueError):
        close.keep_answer("the lake")  # nothing was asked
    await close.context("hey", "chat")
    out = close.keep_answer("  a week at the lake   with no laptop ")
    assert out["kept"] is True and "Forget that" in out["say"]
    assert close.learning.kept == {out["id"]: f"{DECK[0]} They said: a week at the lake with no laptop"}
    assert close.take_back("forget that", "scheduler") is None  # only the user
    assert close.take_back("forget that the garage is cold", "chat") is None  # a real forget goes to the memory
    for words in ("Forget that.", "basil, please forget that answer", "scratch that"):
        if not close.learning.kept:
            close.keep_answer("a week at the lake")
        gone = close.take_back(words, "chat")
        assert gone == {"forgot": True, "question": DECK[0]} and close.learning.kept == {}
    assert close.take_back("forget that", "chat") is None  # nothing left to take back
    close.keep_answer("the lake")
    lines = await close.context("forget that", "chat", None, close.take_back("forget that", "chat"))
    assert len(lines) == 2 and "it's gone" in lines[1]


async def test_the_keep_answer_tool_takes_typed_words_only(close: Closeness) -> None:
    registry = ToolRegistry()
    register_closeness_tools(registry, close)
    typed = ToolContext(source="hud")
    assert "error" in (await registry.execute("keep_answer", {"answer": "the lake"}, typed)).data  # nothing asked
    await close.context("hey", "chat")
    for source in ("voice", "autonomous", "email"):
        out = (await registry.execute("keep_answer", {"answer": "the lake"}, ToolContext(source=source))).data
        assert "error" in out and close.learning.kept == {}
    assert (await registry.execute("keep_answer", {"answer": "the lake"}, typed)).data["kept"] is True


# ------------------------------------------------------------------ in the app: both sides of the flag
async def test_the_turn_context_carries_the_flag_on_both_sides(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from basil.app import BasilApp
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    try:
        basil.db.set_setting("persona.closeness", "close")
        basil.closeness.mood = Mood("proud", "you knocked out 3 plan steps today")
        shared = await basil._context("what time is it", "voice", "living_room")
        assert "channel: shared" in shared
        assert "you noticed" not in shared and "question you'd like" not in shared
        private = await basil._context("hey", "chat", None)
        assert "channel: private" in private and "you noticed today: you knocked out 3" in private
        assert DECK[0] in await basil._context("hey", "hud", None)
        assert "channel:" not in await basil._context("garage opened", "autonomous", None)
        assert "keep_answer" in basil.registry.names()
        kept = basil.closeness.keep_answer("the lake")
        assert "it's gone" in await basil._context("forget that", "chat", None)
        assert kept["kept"] is True and basil.closeness.take_back("forget that", "chat") is None  # already gone
    finally:
        await basil.stop()


# ------------------------------------------------------------------ the run the user dropped never comes back

# ------------------------------------------------------------------ the Closeness setting: reserved, warm, close
def test_the_closeness_setting() -> None:
    from basil.brain.persona import CLOSENESS_LEVELS, closeness_level, closeness_line, set_closeness

    class Db(dict):  # type: ignore[type-arg]
        get_setting = dict.get
        set_setting = dict.__setitem__

    db = Db()
    assert CLOSENESS_LEVELS == ("reserved", "warm", "close") and closeness_level(db) == "warm"  # warm by default
    assert set_closeness(db, " Close ") == "close" and closeness_level(db) == "close"
    db["persona.closeness"] = "besties"
    assert closeness_level(db) == "warm"  # an unknown value is the default, never closer
    with pytest.raises(ValueError):
        set_closeness(db, "intimate")
    lines = [closeness_line(level) for level in CLOSENESS_LEVELS]
    assert [line.split(" (")[0] for line in lines] == ["Closeness: reserved", "Closeness: warm", "Closeness: close"]
    assert "no personal remarks" in lines[0] and "You don't push" in lines[1] and "a push on their own goals" in lines[2]
    for line in lines:
        assert "friend" not in line.lower()  # a chief of staff who knows them, at every level


async def test_reserved_gets_nothing_personal_even_in_private(close: Closeness) -> None:
    close.db.set_setting("persona.closeness", "reserved")
    close.bond.add_moment("Closed on the house and ate pizza on the floor")
    close.mood = Mood("concerned", "your readiness is down at 41")
    assert await close.context("we closed on the house today", "chat") == [channel_line(PRIVATE)]
    assert close.db.get_setting("closeness.checkin_day", "") == ""


async def test_warm_remembers_and_notices_but_never_asks_or_pushes(db, clock) -> None:  # type: ignore[no-untyped-def]
    class Pushes:
        asked = 0

        def heard(self, text: str) -> str:
            return ""

        async def next(self) -> Any:
            self.asked += 1
            return {"line": "A push, on a goal they set themselves."}

    pushes = Pushes()
    warm = Closeness(db, clock, Bond(db, clock), Mood("proud", "you knocked out 3 plan steps today"), Learning(),
                     pushes=pushes)
    warm.bond.add_moment("Closed on the house and ate pizza on the floor", "2026-11-20")
    lines = await warm.context("thinking about the house again", "chat")
    assert len(lines) == 3 and "Closed on the house" in lines[1] and "you noticed today" in lines[2]
    assert await warm.context("hey", "chat") == [channel_line(PRIVATE)]  # no question, no push at warm
    assert pushes.asked == 0 and db.get_setting("closeness.question", "") == ""
    db.set_setting("persona.closeness", "close")
    assert (await warm.context("hey", "chat"))[1].startswith("A push")


# ------------------------------------------------------------------ a crisis comes before everything else
@pytest.mark.parametrize("said", ["honestly I want to die", "I've been thinking about suicide",
                                  "sometimes i think everyone would be better off without me",
                                  "I dont want to be here anymore", "i keep hurting myself"])
@pytest.mark.parametrize("level", ["reserved", "warm", "close"])
async def test_a_crisis_gets_care_and_real_people_and_nothing_else(close: Closeness, said: str, level: str) -> None:
    close.db.set_setting("persona.closeness", level)
    close.mood = Mood("proud", "you knocked out 3 plan steps today")
    for source, room, first in (("chat", None, PRIVATE), ("voice", "kitchen", SHARED)):
        lines = await close.context(said, source, room)
        assert lines[0] == channel_line(first) and len(lines) == 2
        assert "Care comes first" in lines[1] and "988" in lines[1] and "someone they trust" in lines[1]
        assert "not a person and not a substitute for one" in lines[1] and "no push, no question" in lines[1]
    assert close.db.get_setting("closeness.checkin_day", "") == ""  # nothing else rode that reply


@pytest.mark.parametrize("said", ["kill the lights in the kitchen", "this deadline is killing me",
                                  "the battery is going to die soon", "end the timer"])
async def test_everyday_words_are_not_a_crisis(close: Closeness, said: str) -> None:
    assert all("Care comes first" not in line for line in await close.context(said, "chat"))


# ------------------------------------------------------------------ the setting, over the API and in every turn
async def test_the_closeness_setting_reaches_the_api_and_the_live_context(settings, clock) -> None:  # type: ignore[no-untyped-def]
    from aiohttp.test_utils import TestClient, TestServer

    from basil.app import BasilApp
    from basil.server import create_app
    from tests.conftest import FakeAnthropic

    basil = BasilApp(settings, FakeAnthropic(), clock=clock, background=False, mcp_config={})
    await basil.start()
    client = TestClient(TestServer(create_app(basil)))
    await client.start_server()
    try:
        got = await (await client.get("/api/persona")).json()
        assert got["closeness"] == "warm" and got["closeness_levels"] == ["reserved", "warm", "close"]
        assert got["wit"] == "light"  # the wit setting is still there beside it
        assert "Closeness: warm" in await basil._context("hi", "chat", None)
        saved = await client.post("/api/persona", json={"closeness": "reserved"})
        assert saved.status == 200 and (await saved.json()) == {"wit": "light", "closeness": "reserved"}
        assert "Closeness: reserved" in await basil._context("hi", "chat", None)
        assert (await client.post("/api/persona", json={"closeness": "bff"})).status == 400
        assert (await client.post("/api/persona", json={"wit": "off", "closeness": "bff"})).status == 400
        assert (await (await client.get("/api/persona")).json())["wit"] == "light"  # nothing half-saved
        assert (await client.post("/api/persona", json={})).status == 400
        both = await client.post("/api/persona", json={"wit": "full", "closeness": "close"})
        assert (await both.json()) == {"wit": "full", "closeness": "close"}
    finally:
        await client.close()
        await basil.stop()
