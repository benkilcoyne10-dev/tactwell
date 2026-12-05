"""Rewind: put a past day back together from Basil's own records, and write its diary once."""
from __future__ import annotations

import functools
import json
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from basil import paid
from basil.brain import localeval
from basil.brain.engine import Brain as RealBrain
from basil.brain.jobs import HAIKU, JOB_MODEL_KEY, job_costs
from basil.cos.rewind import Rewind, register_rewind_tools
from basil.skills.registry import ToolContext, ToolRegistry
from basil.usage import UsageLedger
from tests.conftest import FakeAnthropic, FakeResponse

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


@pytest.mark.parametrize("switch,over,paid_calls", [("on", False, 1), ("off", False, 0), ("on", True, 0)])
async def test_the_nightly_entry_after_a_failed_local_obeys_paid_background_and_cap_only(  # type: ignore[no-untyped-def]
        settings, bus, db, clock, switch, over, paid_calls):
    """The chat fallback toggle (off here) is about chat turns. A background job asks the paid-background switch and
    the daily cap."""

    class Down:
        async def ready(self):
            return True

        async def complete(self, system, user, max_tokens=400):
            raise RuntimeError("local model answered 404")

    client = FakeAnthropic(create_replies=["Written by Claude."])
    brain = RealBrain(settings, ToolRegistry(), bus, client=client)
    brain.local, brain.background_fn, brain.claude_fallback_fn = Down(), lambda: "local", lambda: False
    db.set_setting(paid.KEY, switch)
    brain.guard = paid.Guard(db, lambda: over, lambda: 5.0)
    db.execute("INSERT INTO episodes(ts, session, role, content) VALUES(?,?,?,?)",
               (clock.now().timestamp(), "console", "user", "Pack list for tomorrow?"))
    clock.freeze(datetime(2026, 11, 26, 23, 5, tzinfo=CHI))
    said = await Rewind(db, clock, brain=brain).nightly()
    assert len(client.create_calls) == paid_calls
    assert (said == "Written by Claude.") is bool(paid_calls) and said


@pytest.mark.parametrize("switch,claude_calls", [("off", 0), ("on", 1)])
async def test_a_cut_off_claude_entry_after_a_failed_local_is_counted_and_the_plain_one_kept(
        settings, bus, db, clock, switch, claude_calls):
    class Down:  # a local model that is up but whose completion fails
        asked = 0

        async def ready(self): return True

        async def complete(self, system, user, max_tokens=400):
            Down.asked += 1
            raise RuntimeError("local model answered 500")

    client = FakeAnthropic()

    async def cut(**kwargs):
        client.create_calls.append(kwargs)
        reply = FakeResponse("Half a sen")
        reply.stop_reason, reply.usage = "max_tokens", {"input_tokens": 900, "output_tokens": 1900}
        return reply

    client.messages.create = cut
    today = lambda: clock.now().date()  # noqa: E731
    brain = RealBrain(settings, ToolRegistry(), bus, client=client)
    brain.ledger, brain.local = UsageLedger(db, today), Down()
    brain.background_fn = lambda: db.get_setting("brain.background", "")
    brain.claude_fallback_fn = lambda: db.get_setting("brain.claude_fallback", "") == "on"
    brain.guard = paid.Guard(db, lambda: False, lambda: 5.0)  # room left under the daily cap
    saved = {"brain.background": "local", "brain.claude_fallback": "off", paid.KEY: switch}
    for key, value in saved.items():
        db.set_setting(key, value)
    quality = {"model": "synthetic", "ready": True}
    localeval.write(settings.data_dir, quality)
    db.execute("INSERT INTO episodes(ts, session, role, content) VALUES(?,?,?,?)",
               (clock.now().timestamp(), "console", "user", "Pack list for tomorrow?"))
    clock.freeze(datetime(2026, 11, 26, 23, 5, tzinfo=CHI))
    rewind = Rewind(db, clock, brain=brain)
    said = await rewind.nightly()

    assert Down.asked == 1 and len(client.create_calls) == claude_calls
    assert said == Rewind.plain(await rewind.day(today()))
    assert json.loads(db.get_setting(f"rewind.diary.{today().isoformat()}"))["text"] == said
    jobs = job_costs(db, today(), 1)["jobs"]
    if claude_calls:
        assert [(j["purpose"], j["runs"], j["claude"], j["local"]) for j in jobs] == [("rewind", 1, 1, 0)]
        assert jobs[0]["cost"] > 0 and brain.ledger.today_cost() > 0
    else:
        assert jobs == [] and brain.ledger.today_cost() == 0
    assert {k: db.get_setting(k) for k in saved} == saved and localeval.load(settings.data_dir) == quality


@pytest.mark.parametrize("switch,over,batches", [("off", False, 0), ("on", True, 0), ("on", False, 1)])
async def test_the_nightly_batch_after_a_failed_local_obeys_paid_background_and_cap(
        settings, bus, db, clock, switch, over, batches):
    """The same night with a client that has the Batches API, which is the way the nightly entry really pays."""

    class Down:  # reachable, but the completion fails
        asked = 0

        async def ready(self): return True

        async def complete(self, system, user, max_tokens=400):
            Down.asked += 1
            raise RuntimeError("local model answered 500")

    submitted: list = []

    class Batches:
        async def create(self, requests):
            submitted.append(requests)
            return {"id": "msgbatch_synthetic"}

        async def retrieve(self, batch_id): return {"processing_status": "ended"}

        async def results(self, batch_id):
            reply = FakeResponse("Half a sen")
            reply.stop_reason, reply.usage = "max_tokens", {"input_tokens": 900, "output_tokens": 1900}

            async def lines():
                yield {"result": {"type": "succeeded", "message": reply}}

            return lines()

    client = FakeAnthropic()
    client.messages.batches = Batches()
    today = lambda: clock.now().date()  # noqa: E731
    brain = RealBrain(settings, ToolRegistry(), bus, client=client)
    brain.ledger, brain.local = UsageLedger(db, today), Down()
    recorded: list = []
    record = brain.ledger.record
    brain.ledger.record = lambda *a, **k: recorded.append(k.get("batch")) or record(*a, **k)
    brain.background_fn = lambda: db.get_setting("brain.background", "")
    brain.claude_fallback_fn = lambda: db.get_setting("brain.claude_fallback", "") == "on"
    brain.guard = paid.Guard(db, lambda: over, lambda: 5.0)
    saved = {"brain.background": "local", "brain.claude_fallback": "off", paid.KEY: switch}
    for key, value in saved.items():
        db.set_setting(key, value)
    quality = {"model": "synthetic", "ready": True}
    localeval.write(settings.data_dir, quality)
    db.execute("INSERT INTO episodes(ts, session, role, content) VALUES(?,?,?,?)",
               (clock.now().timestamp(), "console", "user", "Pack list for tomorrow?"))
    clock.freeze(datetime(2026, 11, 26, 23, 5, tzinfo=CHI))
    rewind = Rewind(db, clock, brain=brain)
    said = await rewind.nightly()

    assert Down.asked == 1 and len(submitted) == batches and client.create_calls == [] and client.stream_calls == []
    assert said == Rewind.plain(await rewind.day(today()))
    assert json.loads(db.get_setting(f"rewind.diary.{today().isoformat()}"))["text"] == said
    jobs = job_costs(db, today(), 1)["jobs"]
    if batches:
        assert recorded == [True]
        assert [(j["purpose"], j["runs"], j["claude"], j["local"]) for j in jobs] == [("rewind", 1, 1, 0)]
        assert jobs[0]["cost"] == pytest.approx(brain.ledger.today_cost()) and jobs[0]["cost"] > 0
    else:
        assert recorded == [] and jobs == [] and brain.ledger.today_cost() == 0
    assert {k: db.get_setting(k) for k in saved} == saved and localeval.load(settings.data_dir) == quality


@pytest.mark.parametrize("local_ok,switch,capped,batches", [
    (True, "on", False, 0), (False, "off", False, 0), (False, "on", True, 0), (False, "on", False, 1)])
async def test_with_haiku_on_the_nightly_entry_spends_only_when_allowed_and_a_refresh_keeps_the_chat_model(
        settings, bus, db, clock, local_ok, switch, capped, batches):
    """Haiku on, conversations on Claude, background on Local, chat fallback off, a saved Ollama quality result."""

    class Local:
        up = local_ok

        async def ready(self): return True

        async def complete(self, system, user, max_tokens=400):
            if not Local.up:
                raise RuntimeError("local model answered 500")
            return "Written locally."

    submitted: list = []

    class Batches:
        async def create(self, requests):
            submitted.append(requests)
            return {"id": "msgbatch_synthetic"}

        async def retrieve(self, batch_id): return {"processing_status": "ended"}

        async def results(self, batch_id):
            reply = FakeResponse("A quiet day.")
            reply.model, reply.usage = HAIKU, {"input_tokens": 900, "output_tokens": 100}

            async def lines():
                yield {"result": {"type": "succeeded", "message": reply}}

            return lines()

    client = FakeAnthropic(create_replies=["Refreshed by Claude."])
    client.messages.batches = Batches()
    today = lambda: clock.now().date()  # noqa: E731
    settings.daily_budget_usd = 5.0
    brain = RealBrain(settings, ToolRegistry(), bus, client=client)
    brain.ledger, brain.local = UsageLedger(db, today), Local()
    brain.mode_fn = lambda: db.get_setting("brain.mode", "")
    brain.background_fn = lambda: db.get_setting("brain.background", "")
    brain.claude_fallback_fn = lambda: db.get_setting("brain.claude_fallback", "") == "on"
    brain.guard = paid.Guard(db, brain.over_budget, lambda: settings.daily_budget_usd)
    saved = {"brain.mode": "claude", "brain.background": "local", "brain.claude_fallback": "off",
             JOB_MODEL_KEY: "haiku", paid.KEY: switch}
    for key, value in saved.items():
        db.set_setting(key, value)
    quality = {"model": "synthetic", "ready": False}
    localeval.write(settings.data_dir, quality)
    db.execute("INSERT INTO episodes(ts, session, role, content) VALUES(?,?,?,?)",
               (clock.now().timestamp(), "console", "user", "Pack list for tomorrow?"))
    clock.freeze(datetime(2026, 11, 26, 23, 5, tzinfo=CHI))
    if capped:
        brain.ledger.record(settings.model, {"input_tokens": 10_000_000}, "chat")
        assert brain.over_budget()
    before = brain.ledger.day()
    rewind = Rewind(db, clock, brain=brain)
    await rewind.nightly()

    assert len(submitted) == batches and client.create_calls == [] and client.stream_calls == []
    if batches:
        assert submitted[0][0]["params"]["model"] == HAIKU
        (model, row), = brain.ledger.day().items()
        assert model.startswith(HAIKU) and (row["input"], row["output"], row["calls"]) == (900, 100, 1)
        assert row["purposes"] == {"rewind": 1}
    else:
        assert brain.ledger.day() == before
    assert {k: db.get_setting(k) for k in saved} == saved and localeval.load(settings.data_dir) == quality

    if switch == "on" and not capped:  # asked for by hand, local down: the chat model, live
        Local.up = False
        with paid.asked():
            entry = await rewind.diary(today(), refresh=True)
        assert entry["text"] == "Refreshed by Claude." and len(submitted) == batches
        assert [c["model"] for c in client.create_calls] == [settings.model] != [HAIKU]


@pytest.mark.parametrize("later", [datetime(2026, 11, 26, 23, 15), datetime(2026, 11, 27, 2, 30)])
async def test_an_unfinished_nightly_batch_is_never_paid_twice(settings, bus, db, clock, monkeypatch, later):
    """Accepted, timed out, cancel raised: no live call; a later run, same night or past midnight, counts it."""
    from basil.brain import batch

    submitted: list = []
    ended = [False]
    ticks = [0.0]

    class Batches:
        async def create(self, requests):
            submitted.append(requests)
            return {"id": "msgbatch_synthetic"}

        async def retrieve(self, batch_id): return {"processing_status": "ended" if ended[0] else "in_progress"}

        async def cancel(self, batch_id): raise ConnectionError("offline")

        async def results(self, batch_id):
            reply = FakeResponse("A quiet day.")
            reply.usage = {"input_tokens": 900, "output_tokens": 100}

            async def lines():
                yield {"result": {"type": "succeeded", "message": reply}}

            return lines()

    async def tick(seconds: float) -> None:
        ticks[0] += seconds

    monkeypatch.setattr(batch, "run_batched",
                        functools.partial(batch.run_batched, sleep=tick, time_fn=lambda: ticks[0]))
    client = FakeAnthropic()
    client.messages.batches = Batches()
    today = lambda: clock.now().date()  # noqa: E731
    brain = RealBrain(settings, ToolRegistry(), bus, client=client)
    brain.ledger = UsageLedger(db, today)
    recorded: list = []
    record = brain.ledger.record
    brain.ledger.record = lambda *a, **k: recorded.append(k.get("batch")) or record(*a, **k)
    brain.guard = paid.Guard(db, lambda: False, lambda: 5.0)
    db.set_setting(paid.KEY, "on")
    db.execute("INSERT INTO episodes(ts, session, role, content) VALUES(?,?,?,?)",
               (clock.now().timestamp(), "console", "user", "Pack list for tomorrow?"))
    clock.freeze(datetime(2026, 11, 26, 23, 5, tzinfo=CHI))
    rewind = Rewind(db, clock, brain=brain)
    night = today()
    pending = batch.PENDING_PREFIX + f"rewind-{night.isoformat()}"
    entry = lambda: json.loads(db.get_setting(f"rewind.diary.{night.isoformat()}"))["text"]  # noqa: E731

    said = await rewind.nightly()
    assert len(submitted) == 1 and client.create_calls == [] and client.stream_calls == []
    assert "msgbatch_synthetic" in db.get_setting(pending) and not db.get_setting("rewind.nightly_date")
    assert said == entry() == Rewind.plain(await rewind.day(night))
    assert recorded == [] and brain.ledger.today_cost() == 0

    ended[0] = True
    clock.freeze(later.replace(tzinfo=CHI))
    same_night = later.date() == night
    assert await rewind.nightly() == ("A quiet day." if same_night else "") and entry() == "A quiet day."
    await rewind.nightly()  # a further tick counts nothing again
    assert len(submitted) == 1 and client.create_calls == [] and client.stream_calls == []
    assert not db.get_setting(pending)
    assert db.get_setting("rewind.nightly_date", "") == (night.isoformat() if same_night else "")
    jobs = job_costs(db, today(), 1)["jobs"]
    assert recorded == [True] and [(j["purpose"], j["runs"], j["claude"]) for j in jobs] == [("rewind", 1, 1)]
    assert jobs[0]["cost"] == pytest.approx(brain.ledger.today_cost()) and jobs[0]["cost"] > 0
