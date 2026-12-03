"""Rewind: put a past day back together from Basil's own records, and write its diary once."""
from __future__ import annotations

import json
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from basil.cos.rewind import Rewind, register_rewind_tools
from basil.skills.registry import ToolContext, ToolRegistry
from tests.conftest import FakeAnthropic

CHI = ZoneInfo("America/Chicago")


class Google:
    async def events(self, start, end):
        return [{"title": "VBOC call with Dana", "start": "2026-11-24T15:00:00-06:00", "end": "2026-11-24T15:45:00-06:00",
                 "location": ""}]


class Fresh:
    available = True

    def items(self):
        return [{"key": "va_address", "title": "Update your address with the VA"}]

    def _status(self):
        return {"va_address": {"status": "done", "at": datetime(2026, 11, 24, 11, 0, tzinfo=CHI).timestamp()}}


class Brain:
    def __init__(self, client):
        self.client = client
        self.available = True
        self.ledger = None
        self.settings = type("S", (), {"model": "claude-opus-5-5"})()


async def test_a_day_comes_back_together_and_the_diary_is_written_once(db, clock):
    day = date(2026, 11, 24)
    db.execute("INSERT INTO health_daily(date, sleep_hours, steps, source, updated_at) VALUES(?,?,?,?,?)",
               ("2026-11-24", 6.4, 104, "garmin", time.time()))
    db.execute("INSERT INTO health_daily(date, sleep_hours, source, updated_at) VALUES(?,?,?,?)",
               ("2026-11-23", 9.9, "demo", time.time()))  # the simulator's sample never counts
    db.execute("INSERT INTO episodes(ts, session, role, content) VALUES(?,?,?,?)",
               (datetime(2026, 11, 24, 9, 0, tzinfo=CHI).timestamp(), "console", "user", "What's on today?"))
    client = FakeAnthropic(create_replies=["You closed out the VA address change and talked with Dana."])
    rw = Rewind(db, clock, google=Google(), fresh=Fresh(), brain=Brain(client))

    db.set_setting("bond.mood_log", json.dumps({"2026-11-24": {"feeling": "proud", "why": "VA address done",
                                                               "intensity": 0.6}}))
    facts = await rw.day(day)
    assert facts["basil_felt"] == {"feeling": "proud", "why": "VA address done"}
    # 104 steps on a finished day is the watch off, not a still day: named, not counted
    assert facts["body"] == {"sleep_hours": 6.4, "watch": "off most of the day (steps not counted)"}
    assert facts["plan_done"] == ["Update your address with the VA"]
    assert facts["events"][0]["title"] == "VBOC call with Dana"
    assert facts["talked_to_basil"]["first_asks"] == ["What's on today?"]
    assert "body" not in await rw.day(date(2026, 11, 23))

    first = await rw.diary(day)
    assert first["text"].startswith("You closed out") and len(client.create_calls) == 1
    assert "<day>" in client.create_calls[0]["messages"][0]["content"]
    again = await rw.diary(day)
    assert again["text"] == first["text"] and len(client.create_calls) == 1  # a past day is written once

    strip = rw.strip(14)
    assert strip[-1]["date"] == "2026-11-26" and any(d["date"] == "2026-11-24" and d["diary"] for d in strip)

    registry = ToolRegistry()
    register_rewind_tools(registry, rw)
    out = (await registry.execute("rewind_day", {"date": "2026-11-24"}, ToolContext())).data
    assert out["diary"] == first["text"] and out["facts"]["plan_done"]


async def test_highlights_lead_with_wins_and_never_count_demo_or_private(db, clock, bus):
    from basil.cos.habits import Habits

    rw = Rewind(db, clock)
    assert await rw.answer("today's highlights") == "Nothing recorded for today yet."
    assert await rw.answer("what were the highlights of the game?") == ""

    add = ("INSERT INTO health_daily(date, sleep_hours, steps, resting_hr, source, updated_at) "
           "VALUES(?,?,?,?,?,?)")
    for d in ("2026-11-23", "2026-11-24", "2026-11-25"):
        db.execute(add, (d, 7.0, 8000, 55, "garmin", time.time()))
    db.execute(add, ("2026-11-22", 1.0, 99000, 20, "demo", time.time()))
    db.execute(add, ("2026-11-26", 8.0, 6000, 55, "garmin", time.time()))
    habits = Habits(db, bus, today_fn=lambda: date(2026, 11, 26))
    await habits.add("Quiet one", private=True)
    await habits.set("quiet_one")
    await habits.set("meditate")

    slides = await rw.highlights(date(2026, 11, 26))
    assert [s["kind"] for s in slides] == ["habits", "sleep", "steps", "resting_hr"]  # wins first
    assert [s["win"] for s in slides] == [True, True, False, False]
    assert await rw.answer("Basil, today's highlights.") == (
        "Today: 1 habit checked off. 8.0 hours of sleep, 1.0 above your usual. "
        "6,000 steps, 2,000 below your usual. Resting heart rate 55, your usual.")


async def test_the_reel_route_comes_before_the_day_route():
    """GET /api/rewind/highlights must not be read as a day named "highlights"."""
    src = (Path(__file__).parents[1] / "basil" / "server.py").read_text(encoding="utf-8")
    assert 0 < src.index('add_get("/api/rewind/highlights"') < src.index('add_get("/api/rewind/{day}"')


async def test_tonights_entry_writes_itself_once(db, clock):
    db.execute("INSERT INTO episodes(ts, session, role, content) VALUES(?,?,?,?)",
               (clock.now().timestamp(), "console", "user", "Pack list for tomorrow?"))
    client = FakeAnthropic(create_replies=["You got ready for the trip."])
    rw = Rewind(db, clock, brain=Brain(client))
    assert await rw.nightly() == ""  # 10 AM: too early
    clock.freeze(datetime(2026, 11, 26, 23, 5, tzinfo=CHI))
    assert await rw.nightly() == "You got ready for the trip."
    assert await rw.nightly() == "" and len(client.create_calls) == 1  # once a night


async def test_an_entry_cut_off_by_the_cap_is_not_kept(db, clock):
    """The model thinks before it writes, and that counts toward max_tokens. An entry that ran into the cap stops
    mid-sentence, so the plain entry from the day's facts is saved instead."""
    day = date(2026, 11, 24)
    db.execute("INSERT INTO episodes(ts, session, role, content) VALUES(?,?,?,?)",
               (datetime(2026, 11, 24, 9, 0, tzinfo=CHI).timestamp(), "console", "user", "What's on today?"))

    class Cut:
        def __init__(self):
            self.messages, self.calls = self, []

        async def create(self, **kw):
            self.calls.append(kw)
            return {"content": [{"type": "thinking", "thinking": "", "signature": "s"},
                                {"type": "text", "text": "You closed out the VA address change and then you tal"}],
                    "stop_reason": "max_tokens", "usage": None, "model": "claude-opus-5-5"}

    client = Cut()
    rw = Rewind(db, clock, google=Google(), fresh=Fresh(), brain=Brain(client))
    entry = await rw.diary(day)
    assert "you tal" not in entry["text"] and entry["text"] == rw.plain(await rw.day(day))
    assert client.calls[0]["max_tokens"] >= 1500 and client.calls[0]["output_config"] == {"effort": "low"}


async def test_an_empty_day_and_no_model(db, clock):
    rw = Rewind(db, clock)
    assert (await rw.diary(date(2026, 11, 20)))["text"] == "Basil has nothing recorded for this day."
    assert json.loads(db.get_setting("rewind.diary.2026-11-20"))["text"]


def test_strip_carries_basil_s_mood_per_day(db, clock):
    db.set_setting("bond.mood_log", json.dumps({
        "2026-11-24": {"feeling": "proud", "why": "you got the VA address done", "intensity": 0.6},
        "2026-11-25": {"feeling": "something new", "why": "", "intensity": 0.3},
        "2026-11-26": {"why": "no feeling recorded"},
    }))
    strip = {d["date"]: d for d in Rewind(db, clock).strip(5)}
    assert strip["2026-11-24"]["mood"] == {"feeling": "proud", "why": "you got the VA address done", "color": "#7e9fd9"}
    assert strip["2026-11-25"]["mood"]["color"] == "#7e9fd9"  # an unknown feeling still gets a colour
    assert strip["2026-11-26"]["mood"] is None and strip["2026-11-23"]["mood"] is None  # never filled in


def test_strip_survives_a_broken_mood_log(db, clock):
    db.set_setting("bond.mood_log", "not json")
    assert all(d["mood"] is None for d in Rewind(db, clock).strip(3))
    db.set_setting("bond.mood_log", "[1, 2]")
    assert all(d["mood"] is None for d in Rewind(db, clock).strip(3))


async def test_a_morning_entry_for_a_finished_day_is_written_once_more(db, clock):
    day = date(2026, 11, 20)
    morning = datetime(2026, 11, 20, 9, 0, tzinfo=CHI).timestamp()
    db.set_setting("rewind.diary.2026-11-20", json.dumps({"text": "Only the morning.", "at": morning}))
    rw = Rewind(db, clock)
    assert (await rw.diary(day))["text"] == "Only the morning."  # nothing on record: the words are not lost
    db.set_setting("rewind.diary.2026-11-20", json.dumps({"text": "Only the morning.", "at": morning}))
    db.execute("INSERT INTO episodes(ts, session, role, content) VALUES(?,?,?,?)",
               (datetime(2026, 11, 20, 18, 0, tzinfo=CHI).timestamp(), "console", "user", "Book the truck"))
    whole = await rw.diary(day)
    assert whole["text"] != "Only the morning." and await rw.diary(day) == whole
