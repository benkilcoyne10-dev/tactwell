"""'Stop telling me about X': mutes hold until undone, are kept as rules in the user's words, and Us lists them."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from basil.clock import Clock
from basil.cos.headsup import HeadsUp, register_headsup_tools
from basil.cos.mutes import topic_for
from basil.memory.learning import LearningMemory
from basil.memory.store import MemoryStore
from basil.skills.registry import ToolRegistry

CHI = ZoneInfo("America/Chicago")


class Weather:
    enabled = True

    async def get(self):
        return {"available": True, "now": {"feels_f": 2, "wind_mph": 5},
                "hours": [{"time": "2026-12-02T21:00", "label": "Light snow", "icon": "snow", "precip_pct": 70}],
                "days": [{"date": "2026-12-03", "high_f": 22, "low_f": 5, "label": "Light snow", "precip_pct": 70}]}


class Fresh:
    available = True

    def open_items(self):
        return [{"key": "jf", "title": "Get the JF clearance letter", "days_left": 1}]


class Notifier:
    def __init__(self):
        self.said = []

    async def notify(self, kind, text, **kw):
        self.said.append((kind, text))


def make(db, bus, h=20, m=0):
    c = Clock("America/Chicago")
    c.freeze(datetime(2026, 12, 2, h, m, tzinfo=CHI))
    hu = HeadsUp(c, db, Weather(), None, None, Fresh(), notifier=Notifier())
    hu.home_place = "Springfield"
    hu.learning = LearningMemory(MemoryStore(db), bus)
    return hu


def test_topic_words():
    assert topic_for("stop telling me about the snow") == "weather"
    assert topic_for("I don't need birthday reminders") == "birthdays"
    assert topic_for("the evening look-ahead") == "evening look-ahead"
    assert topic_for("packages") == "packages and mail"
    assert topic_for("the JF letter") is None


async def test_muting_a_topic_hides_it_and_saves_a_rule(db, bus):
    hu = make(db, bus)
    assert any(i["kind"] == "weather" for i in await hu.items())
    out = hu.mute("stop telling me about the weather")
    assert out["label"] == "weather" and out["rule_id"]
    kinds = {i["kind"] for i in await hu.items()}
    assert "weather" not in kinds and "plan" in kinds  # only the topic he named
    rules = [r["content"] for r in hu.learning.rules()]
    assert "Don't tell me about weather" in rules
    assert hu.mute("the snow alerts")["already"] is True  # same topic, no duplicate
    assert len(hu.muted()) == 1


async def test_undo_brings_it_back_and_removes_the_rule(db, bus):
    hu = make(db, bus)
    mute = hu.mute("weather")
    assert hu.unmute(mute["id"]) is True and hu.unmute(mute["id"]) is False
    assert hu.learning.rules() == []
    assert any(i["kind"] == "weather" for i in await hu.items())


async def test_removing_the_rule_on_memory_page_ends_the_mute(db, bus):
    hu = make(db, bus)
    mute = hu.mute("weather")
    hu.learning.store.forget(mute["rule_id"])
    assert hu.muted() == []
    assert any(i["kind"] == "weather" for i in await hu.items())


async def test_one_recurring_heads_up_by_its_words_across_days(db, bus):
    hu = make(db, bus)
    tool = ToolRegistry()
    register_headsup_tools(tool, hu)
    out = await tool.get("mute_heads_up").handler({"which": "the clearance letter one"}, SimpleNamespace(source="chat"))
    assert out["muted"] == "Due tomorrow: Get the JF clearance letter" and out["id"] == "key:plan:jf"
    hu.clock.freeze(datetime(2026, 12, 3, 9, tzinfo=CHI))  # the next day's key ends in a new date
    assert not any(i["kind"] == "plan" for i in await hu.items())
    assert any(i["kind"] == "weather" for i in await hu.items())


async def test_muted_topics_leave_the_evening_rundown(db, bus):
    hu = make(db, bus, 20, 31)
    before = await hu.evening()
    assert "Springfield: 22 and light snow" in before and "Due tomorrow" in before
    hu.mute("weather")
    after = await hu.evening()
    assert "Springfield" not in after and "snow" not in after.lower() and "Due tomorrow" in after
    hu.mute("evening look-ahead")
    assert await hu.evening_tick() == "" and hu.notifier.said == []


async def test_only_owner_can_mute_and_unmute_tool(db, bus):
    hu = make(db, bus)
    reg = ToolRegistry()
    register_headsup_tools(reg, hu)
    mute = reg.get("mute_heads_up").handler
    refused = await mute({"which": "weather"}, SimpleNamespace(source="autonomous"))
    assert "error" in refused and hu.muted() == []
    assert (await mute({"which": "weather"}, SimpleNamespace(source="voice")))["muted"] == "weather"
    unmute = reg.get("unmute_heads_up").handler
    assert "error" in await unmute({"which": "birthdays"}, None)
    assert (await unmute({"which": "you can tell me about the snow again"}, None))["unmuted"] == "weather"
    assert hu.muted() == []


async def test_unclear_words_are_refused(db, bus):
    hu = make(db, bus)
    try:
        hu.mute("that thing")
    except ValueError as exc:
        assert "say what to stop" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_filler_words_point_at_no_heads_up():
    from basil.cos.headsup import _hits

    wind = {"kind": "weather", "text": "Windy this afternoon: gusts to 35."}
    assert _hits("the dentist thing", wind) == 0 and _hits("the gust one", wind) == 1
